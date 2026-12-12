# ALIP v3: adversarial review

Date: 30 November 2026. Reviewer: an independent agent with no part in the build. Read-only on the project; the
only file written is this report. Nothing was fixed. `frontend/` and `backend/.venv` were not reviewed.

Short verdict: the tested core (Appendix C) is faithfully reproduced and the build's documents are unusually candid
about what was never run. But the pipeline behind the core makes **decisions that are wrong and that no person
confirmed** (the tally marks items SUPPLIED on evidence that does not show supply; the seizure reader silently
drops seized items), **re-running a stage destroys a person's corrections**, and **the "finished" gate and the
"gate rule" are much weaker than the documents say**. All of this passes the 122 tests, because the tests use
one friendly synthetic bundle and do not attack these rules.

Counts: 4 CRITICAL, 9 HIGH, 13 MEDIUM, 10 LOW.

---

## (a) How the review was done

### Read in full
`CLAUDE.md`; `backend/app/db/sql/0001_core.sql`, `0002`, `0003`, `0004`, `0006`, `0008`, `0009`; all of
`backend/app/pipeline/` (runner, common, s1 to s12, ocr/align, ocr/engines); `app/domain/*`; `app/rag/*`;
`app/services/*`; `app/api/deps.py`; `app/core/storage.py`; `app/worker.py`; `app/config.py`; `app/db/session.py`;
`app/rules/segment_cues.yaml`; `tests/conftest.py`, `tests/synth.py`, `tests/test_core_schema.py`,
`tests/test_pipeline_e2e.py`, `tests/test_rules.py` (lines 105 to 317); `docker-compose.yml`,
`docker-compose.prod.yml`, both Dockerfiles, all of `deploy/`, `.github/workflows/ci.yml`, `Makefile`,
`.env.example`, `backend/requirements.lock`; `docs/BUILD_STATUS.md`, the tail of `docs/BUILD_LOG.md`,
`docs/evidence/*`.

Architecture PDF (text extracted with PyMuPDF, 65 pages): chapters 3, 4, 9, 15, 16, 17 and Appendices A, C, D read
in full; chapter 11 searched by script. Prompts file: the Gate line of every step.

### Read in part only (grep or headings)
`0005_extraction.sql` (foreign keys and table list only), `0007_rag.sql` (references only), `app/main.py`
(lines 56 to 159), the route files (decorators and signatures only), `docs/DECISIONS.md` (headings),
`docs/SECURITY.md`, `docs/ARCHITECTURE.md`, `README.md` (grep only), `tests/test_domain.py` and
`tests/test_api_security.py` (test names only).

### Commands run, with real output

1. Full suite (from `backend`): `.venv\Scripts\python.exe -m pytest`
```
122 passed, 1 warning in 47.51s
```
2. `ruff check app tests scripts --no-cache` -> `All checks passed!`
3. `mypy app` -> `Success: no issues found in 53 source files` (the evidence file says 51: files were still being
   added while this review ran).
4. Appendix C against `0001_core.sql`, whitespace-normalised `diff` of the PDF text (lines of pages 59 to 61) and
   the file. The only differences:
```
2,3c2,8     (header comment replaced)
5d9         < DROP SCHEMA IF EXISTS alip CASCADE;
268,269c272 (the 'LOW (original + xerox)' line the PDF text layer broke in two is rejoined)
```
5. Every cue of `segment_cues.yaml` searched in the PDF text (script in the reviewer's temp folder). Output:
```
-- code cues not found literally in chapter 11 (found elsewhere in PDF?)
  M02   'charge sheet no'              in whole PDF: True
  M02   'charge-sheet no'              in whole PDF: False
  M14   'statement under section 161'  in whole PDF: True
  M17   'statement of the accused'     in whole PDF: False
  M23   'seizure memo'                 in whole PDF: True
-- item_kinds keywords not in section 16.4
  M33A 'c.d.' False | 'compact disc' False | 'pendrive' False | 'laptop' False
  M33C 'chq' False   M33F 'minutes book' False   M33H 'statement of account' False | 'pass book' False
  M33I 'e-mail' False   (M33H 'bank statement', M33K 'certificate under section 65b': elsewhere in the PDF)
-- boundary words not in chapter 9
  'further charge sheet' False | 'p.s.' False | 'dist.' False | 'f.i.r. no' False | 'charge-sheet no' False
  'final report no' False   (the other header words are elsewhere in the PDF)
```
6. Pure-function probes (`probe1.py` in the reviewer's temp folder, imports `app.*`). Real output, shortened:
```
== normalise_identifier
Nos. 12                 -> 'S12'
G.P. 68/03              -> 'GP68/3'
G.P. 068/03             -> 'GP068/3'
== find_identifiers
Cheque No. 984100 12/03/2002 for Rs 5000      -> [('cheque', '984100 12', '98410012')]
Cheque 984100 01/04/2002 5,59,419.44          -> [('cheque', '984100 01', '98410001')]
cheque no. 984100 2 pages                     -> [('cheque', '984100 2', '9841002')]
obtained by misrepresentation of facts        -> [('serial', 'epresentation', 'EPRESENTATION')]
in disregard of the rules                     -> [('serial', 'egard', 'EGARD')]
Sr. Inspector of Police                       -> [('serial', 'Inspector', 'INSPECTOR')]
cheques 550703 to 550710                      -> [('cheque', '550703', '550703')]
Contract note no. 45                          -> []
account 2002-03                               -> [('account', '2002', '2002')]
== find_amounts
cheque numbers 984100 and 984101              -> [('rs 984100', '984100')]
Two registers 2001-02                         -> [('rs 2001', '2001')]
papers 1 to 9                                 -> [('rs 1', '1')]
Rs. 5 lakh                                    -> [('Rs. 5', '5')]
== tokenise_sections
u/s 406, 420 IPC and 66 IT Act                -> [('IPC','406'), ('IPC','420'), ('IPC','66')]
Sections: 420, 467 IPC r/w 13(1)(d) Prevention of Corruption Act -> [('IPC','420'), ('IPC','467'), ('IPC','13(1)(d)')]
Sections 406, 420 IPC dated 12.03.2002        -> [('IPC','406'), ('IPC','420'), ('IPC','12'), ('IPC','03')]
Sections 420 IPC and jobs and 34              -> [('IPC','420'), ('BSA','34')]
== memo no (regex of s9_seizure)
The panchnama not signed by the accused       -> 't'
seizure memo notwithstanding                  -> 'twithstanding'
== parse_items
articles-word inside wrapped line of item 3   -> [('4', 'One CD'), ('5', 'One pen drive')]      (items 1-3 gone)
continuation line starting upper-case         -> [('1', 'Cheque book of Sample Bank containing cheques'), ('2', 'One CD')]
numbering restarts + panch names              -> [('1','Ledger'), ('2','Cash book'), ('1','Cheque No. 984100'), ('2','Pass book'), ('1','Ramesh Synthetic, Sampletown'), ('2','Suresh Synthetic, Sampletown')]
table style no punctuation                    -> []
== physical_fields
CD seized by Sr. Inspector "from the table"   -> {'label_text': 'from the table', 'serial_no': 'Inspector', 'capacity': None}
== printed number
"2002\nIN THE COURT"                          -> (2002, '2002', 0.9, 'top_line')
"Total   4500\nabc\ndef"                      -> (4500, 'Total   4500', 0.6, 'top_line')
== copy kind
The original complaint was lodged in 2002     -> ('original', 'original')
== chunk split fuzz
split_unit lossy cases: 0 of 300
```
7. Database scenario probe (`test_probe.py` in the reviewer's temp folder; it reuses the fixtures of
   `tests/conftest.py` and the helpers of `tests/test_pipeline_e2e.py`, on a scratch embedded PostgreSQL in the
   temp folder; a four-page SYNTHETIC bundle typed by the reviewer). Command:
   `python -m pytest <temp>\test_probe.py -p tests.conftest -p no:cacheprovider -s`. Real output, shortened:
```
### A. seized items stored (the memo lists office 1,2 and residence 1,2,3 = FIVE articles)
    {'no': '1', 'description': 'Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002', 'item_kind': 'M33C', ...}
    {'no': '2', 'description': 'Cheque No. 111111 dated 01/03/2002 for Rs. 50,000', 'item_kind': 'M33C', ...}
    {'no': '3', 'description': 'Cheque book of Sample Bank containing cheques', 'item_kind': 'M33C', 'amount': None}
### A. all issues of kinds raised after phase 2
    {'kind': 'ocr_digit_disagreement', 'count': 2}
    {'kind': 'printed_page_not_found', 'count': 1}
### B/C. register
    {'item_no': '1', 'written_in_list': 'Cheque No. 984100 ...', 'supply_position': 'SUPPLIED', 'pass_no': 1,
     'matched_on': 'same identifier on both sides: cheque 984100',
     'supplied_text': 'Letter dated 16/04/2002 from the bank To the Investigating Officer We confirm that cheque no. 984100 was returned unpaid by this branch.', 'confirmed_by': None}
    {'item_no': '2', 'written_in_list': 'Cheque No. 111111 dated 01/03/2002 for Rs. 50,000', 'supply_position': 'SUPPLIED', 'pass_no': 2,
     'matched_on': 'same kind (M33C), date 2002-03-01 and amount 50000.00',
     'supplied_text': 'Cheque No. 222222 dated 01/03/2002 for Rs. 50,000 Sample Bank, Sampletown Branch', 'confirmed_by': None}
### offences extracted from 'Sections: 420 IPC and 66 IT Act'
    {'id': 1, 'act': 'IPC', 'section': '420', ...}   {'id': 2, 'act': 'IPC', 'section': '66', ...}
### J. tally re-run identical: True touched 0
### D. offences after the person's correction + confirmation
    {'id': 1, 'act': 'IPC', 'section': '420', 'created_by': 'rule:sections_line', 'confirmed_by': 'reviewer1', 'superseded_by': None}
    {'id': 2, 'act': 'IPC', 'section': '66', 'created_by': 'rule:sections_line', 'confirmed_by': None, 'superseded_by': 3}
    {'id': 3, 'act': 'Other', 'section': '66', 'created_by': 'reviewer1', 'confirmed_by': 'reviewer1', 'superseded_by': None}
phase2 again: [(3, 'done')]
### D. offences after phase 2 is simply run again
    {'id': 1, 'act': 'IPC', 'section': '420', 'created_by': 'rule:sections_line', 'confirmed_by': 'reviewer1', 'superseded_by': None}
    {'id': 3, 'act': 'Other', 'section': '66', 'created_by': 'reviewer1', 'confirmed_by': 'reviewer1', 'superseded_by': None}
    {'id': 4, 'act': 'IPC', 'section': '420', 'created_by': 'rule:sections_line', 'confirmed_by': None, 'superseded_by': None}
    {'id': 5, 'act': 'IPC', 'section': '66', 'created_by': 'rule:sections_line', 'confirmed_by': None, 'superseded_by': None}
### E. after a person CONFIRMS the semantic proposal
    {'status': 'MATCHED', 'pass_no': 4, 'confirmed_by': 'reviewer1'}
### E. after the same person REJECTS the OTHER proposal on that line
    {'status': 'PROBABLE', 'pass_no': 4, 'confirmed_by': None, 'handover_item_id': 1}
### K. MISFILED naming a report of another case: ACCEPTED -> MISFILED 2
### F. statuses of this report: confirmed by a person vs not
    {'confirmed': 1, 'unconfirmed': 32}
### F. check views before finishing
    {'chk': 'status_without_span', 'count': 24}  {'chk': 'open issues (all)', 'count': 3}  {'chk': 'open HIGH issues', 'count': 2}
### F. finish_book: ACCEPTED, state = finished by reviewer1
### M. phase 2 after a person confirmed one panch row: [(4, 'waiting_review'), (5, 'queued')]
    {'id': 5, 'book_id': 1, 'payload': {'phase': 2}, 'status': 'queued', 'attempts': 1,
     'last_error': 'IntegrityError: (psycopg.errors.ForeignKeyViolation) update or delete on table "panchnama" violates foreign key constraint "panch_panchnama_id_fkey" on table "panch" ...'}
### H. index rows stored (the index has 7 rows over two pages)
    serial 1, 2, 3, 4 only, all index_file_page 2
### H. index issues
    {'kind': 'index_anomaly', 'description': 'Index of the bundle (file pages 2-2): rows without a page: 1, 2, 3, 4; 4 rows not resolved to a file page.'}
2 passed in 9.81s
```
8. `python -m pytest -k test_T4` -> `1 failed, 121 deselected` (ForeignKeyViolation: the T tests only pass in file order).
9. Usage greps over `tests/` and `app/` (results quoted in the findings).

Side effects of the review inside the repository: the first full `pytest` run used the builder's own git-ignored
folders `backend/.pgtest` and `backend/.pytest_cache`. Everything else was written to the reviewer's temp folder.

---

## (b) Findings

Line numbers are those of the files as they stood during the review.

### CRITICAL

**C1. The tally marks a seized item SUPPLIED when any supplied paper merely mentions its number.**
`backend/app/pipeline/s10_handover.py:71`, `backend/app/pipeline/s11_tally.py:72-79`, enshrined by
`backend/tests/test_rules.py:175-178`.
What is wrong: a supplied item gets as identifiers every number found in the WHOLE text of its span
(`store_identifiers(conn, whole, ...)`), and pass 1 matches on the identifier alone, with no check of the kind
of thing. A bank letter that says "cheque no. 984100 was returned unpaid" therefore "supplies" seized cheque
984100. The unit test asserts exactly this (a seized M33C matched to an M33I).
Why it matters: SUPPLIED is the one position that takes an item OFF the list for the application for copies. A
false SUPPLIED hides a paper the police did not hand over. It is decided by code, `confirmed_by` is empty, and
the export counts it as "Fully supplied".
Reproduce: probe 7, block B/C, item 1.
Suggested fix: take the identifiers of a supplied item from its own heading or description, not from every line
of the span; make a cross-kind identifier hit PROBABLE, for a person; show "mentioned in" as a separate result.

**C2. Pass 2 marks a different cheque SUPPLIED.**
`backend/app/pipeline/s11_tally.py:81-87`, with `s10_handover.py:56` and `s9_seizure.py:121`.
What is wrong: same kind + same date + same amount gives MATCHED even when both sides carry identifiers of the
same kind that differ. Seized cheque 111111 was matched to supplied cheque 222222. The date and the amount of a
supplied item are simply the FIRST date and the FIRST rupee amount anywhere in its pages, and `find_amounts`
misreads plain words as amounts (H5), so the three "equal" values are often accidents.
Why it matters: several cheques of one date and one amount are ordinary in these cases. Same consequence as C1.
The specification's wording is "when no identifier matches"; two different numbers of the same kind is a
contradiction, not an absence.
Reproduce: probe 7, block B/C, item 2. No test covers pass 2 at all (grep for "pass 2" in `tests/`: only the
hand-written fixture rows of `test_core_schema.py`).
Suggested fix: pass 2 must refuse a pair whose same-kind identifiers differ; and return PROBABLE unless a person
confirms.

**C3. The seizure reader silently drops seized items.** `backend/app/pipeline/s9_seizure.py:52-53, 60-61, 115-117`.
Three separate losses, none of which raises an issue:
1. A memo that restarts its numbering (office 1, 2; residence 1, 2, 3) loses every item whose number was already
   used: line 115-117 treats it as "already stored" and skips it. Five articles in, three stored, zero issues.
2. A continuation line that does not start with a lower-case letter is thrown away (line 60). "3. Cheque book ...
   containing cheques / No. 984101 to 984110" is stored without its numbers, so it has no identifiers and can
   never match or conflict.
3. If the first line containing "seized", "article" or "muddamal" comes late (for example inside the wrapped
   text of item 3), every item before it is discarded (line 52-53).
Also: panch names under a heading that does not begin with "Panch" ("Names of the panchas") are parsed as
articles; they are only kept out when their numbers collide with real ones.
Why it matters: the seizure list is the left-hand side of the whole tally. An item that is never stored can
never appear as NOT SUPPLIED. `docs/BUILD_STATUS.md` step 15 says "Items exactly as written with their page".
Reproduce: probe 7 block A; probe 6 `parse_items`.
Suggested fix: never skip a parsed line silently; store repeated numbers with a section qualifier or raise an
issue naming the line and its page; append every unnumbered line to the item above; make the
"articles" anchor the LAST heading before the first numbered line, not the first mention anywhere.

**C4. Running phase 2 again destroys a person's correction and brings the wrong machine value back.**
`backend/app/pipeline/s8_extract.py:396-398`, with `backend/app/services/evidence.py:150-152`.
What is wrong: a correction marks the OLD row `superseded_by = new`. The clean-up before re-extraction protects a
row only if some other row points AT it, so the superseded machine row (unconfirmed, `rule:`) is deleted, and the
extractor then inserts the same wrong value again as a fresh, active row. The person's corrected row and the
machine's wrong row are now both current. A rule row a person merely confirmed is duplicated (the confirmed one
stays, a new unconfirmed copy appears). If a person confirmed a child row (a `panch`) and not its parent, the
delete of the parent fails on a foreign key and the whole job fails, three times, after which the book is set to
`failed`.
Why it matters: phase 2 is re-run in normal work (every time more spans are confirmed, "Continue" is pressed
again). "Nothing is overwritten", "a correction is a new row, the old row is kept" and "never touches a row a
person has confirmed" (`pipeline/common.py:6-7`) are all broken by an ordinary second run.
Reproduce: probe 7, blocks D and M.
Suggested fix: never delete a row that has `superseded_by` set; skip inserting a rule row when an active row for
the same span, page and words exists (confirmed or superseding); delete children and parents by one rule.

### HIGH

**H1. A book can be marked FINISHED with unconfirmed machine statuses, statuses that contradict the spans, and
open digit disagreements.** `backend/app/db/sql/0004_bundle.sql:227-247`; claim at `docs/BUILD_STATUS.md` step 12
("a book cannot be marked finished while a check shows rows") and `backend/app/pipeline/s12_checks.py:5-6`.
The trigger checks five things only: page rows, pages without a span, X99, pages without a confirmed span, and
that a status ROW exists. It does not check that a person confirmed any status, nor `check_status_without_span`,
`check_span_contradicts_status`, `check_span_outside_book`, `check_broken_chain`, unconfirmed boundaries, or open
high issues. Probe 7 block F: finished with 32 of 33 statuses unconfirmed, 24 rows in
`check_status_without_span`, 2 open HIGH issues. Stage 7 itself writes PRESENT rows (`s7_segments.py:244, 259`,
the form-column ones from one-word cues such as "sections" and "witnesses"), so the grid can be "complete"
without a person. The only test (`test_rules.py:253`) tries to finish an empty book.
Fix: the trigger should read every check view for the book and require `confirmed_by` on statuses and extents.

**H2. The gate rule ("a stage may start only when the previous stage's checks are clean") is enforced for two
stages out of thirteen.** `backend/app/pipeline/runner.py:88-102`; claim at `runner.py:14-17`.
`index`, `boundaries`, `duplicates`, `segments` and `tally` have the gate `_none`. `compare` and `page_layer`
start when each page has ONE reading, although the stage-2 check is two (the end-to-end test asserts the run goes
on with a one-reading page, `test_pipeline_e2e.py:83`). `seizure` and `handover` start when ANY ONE span of the
book is confirmed (`runner.py:79-81`). `extract` checks boundaries, not spans. The tally runs with X99 pages,
open conflicts and open digit issues. Stage 12 is not a stage in the runner at all. Phase 2 also runs on a book
already marked finished (probe 7, job 5).
Fix: give every stage the check of the stage before it, or say plainly in the documents which gates exist.

**H3. Identifier reading and normalisation are wrong on ordinary inputs.** `backend/app/domain/identifiers.py:24, 38-41, 54, 60`.
* line 54: the number pattern allows spaces, so a cheque number followed by any number is merged with it:
  "Cheque No. 984100 12/03/2002" gives `98410012`. In a table row a number is nearly always followed by a date
  or an amount. Result: no match, a false "NOT SUPPLIED", and a missed conflict.
* line 60 (and `s9_seizure.py:37`): "sr" with no word boundary: "misrepresentation" yields serial
  `EPRESENTATION`, "disregard" yields `EGARD`, "Sr. Inspector" yields `INSPECTOR`. Because supplied items take
  identifiers from all their text (C1), two supplied papers that both say "misrepresentation" become an open
  supplied-side conflict, and a seized and a supplied paper that share the word MATCH on pass 1.
* line 24: "Nos. 12" normalises to `S12` (the alternation tries "no" before "nos").
* lines 38-41: the comment says `'G.P. 068/03' -> 'GP68/03'`; the code gives `GP068/3`, and `G.P. 68/03` gives
  `GP68/3`: the two do NOT compare equal.
* a range ("550703 to 550710") yields only the first number; two-digit numbers are never found.
`docs/BUILD_STATUS.md` step 15 says "identifiers normalised (30 tests)": the 30 tests of `test_domain.py` cover
dates, amounts, sections and more, not 30 identifier cases.
Fix: stop the number at the first space unless the next group is a short digit group of the same number; add
word boundaries; add each of the inputs above as a test first.

**H4. Sections of law are attributed to the wrong Act and written to the database.**
`backend/app/domain/values.py:137-140` (rule "the Act named nearest BEFORE the number wins").
In these papers the Act follows its numbers. "420 IPC and 66 IT Act" stores IPC 66; "r/w 13(1)(d) Prevention of
Corruption Act" stores IPC 13(1)(d); a date on the line becomes IPC 12 and IPC 03; the words "jobs and" are read
as the Act "BSA" (`values.py:102-109`, patterns with no word boundary). The rows land in `charge_sheet_offence`
with `act = 'IPC'`. `CLAUDE.md`: never write a section number that was not read. Here a section of an Act the
paper never applied it to is written. Reproduce: probe 6 and probe 7.
Fix: attach a number to the Act that FOLLOWS its group; never fall back across "and" / "r/w" to a previous Act;
store `Other` with the words as written when the Act is not named.

**H5. Amounts are read from plain words.** `backend/app/domain/values.py:52` (`rs` with no word boundary).
"Two registers 2001-02" gives Rs 2001; "cheque numbers 984100" gives Rs 984100; "papers 1 to 9" gives Rs 1; "Rs. 5
lakh" gives 5. The value goes into `seized_item.amount` / `amount_as_written` and `handover_item.amount`, and
pass 2 of the tally decides MATCHED on it (C2).

**H6. An exact duplicate page is extracted a second time as a second fact.**
`backend/app/pipeline/s8_extract.py:392-407`; accepted as correct by `backend/tests/test_pipeline_e2e.py:123, 196`.
File page 12 of the test bundle is an exact repeat of page 8. It gets its own M14 span and a second `statement`
row ("Witness One" twice). Stage 6 links the pages; nothing downstream reads the link. The same would happen to a
seizure memo bound twice with a mis-read date (`s9_seizure.py:94` de-duplicates only on equal memo number and
date). One thing is counted twice, which the design rules forbid for seized items.

**H7. Rejecting one proposal wipes a person's confirmation of another.** `backend/app/services/evidence.py:68-77`.
After a person confirms a pass-4 proposal (MATCHED in their name), rejecting a second proposal on the same line
sets the line back to PROBABLE with `confirmed_by` NULL, because the code cannot tell a confirmed pass-4 reference
from an unconfirmed one. Reproduce: probe 7 block E. `set_partial`, `reject_match` and the s11 PARTIAL branch have
no test at all (grep: 0 hits for `set_partial`, `PARTIAL` appears only in `test_core_schema.py`).

**H8. The index reader loses the last page of an index, and the last index row swallows the rest of the report.**
`backend/app/pipeline/s4_index.py:46`; `backend/app/pipeline/s7_segments.py:151-153`.
A continuation page needs four parsed rows; a last page with one to three rows is dropped without an issue (probe
7 block H: 7 rows, 4 stored). For the last row, the span runs to the end of the report: in the build's own test
the bail application is given pages 10 to 12, a blank page and a repeated statement (`test_pipeline_e2e.py:123`),
which is a guess, not a rule hit. Also `s4_index.py:93`: unresolved rows are reported as "rows without a page"
(the test for "no page" matches the text "no page of this book is printed N").

**H9. A long stage is taken for a dead worker.** `backend/app/pipeline/runner.py:125-128, 136-140`; `backend/app/config.py:56` (`worker_stale_minutes = 10`).
The heartbeat is written only between stages. OCR of a whole book is one stage and one transaction
(`s2_ocr.py:39-65`); at 300 DPI with two engines it will exceed ten minutes on any real book. With a second
worker (the scale-out the worker docstring describes) the job is re-queued and run twice at once. With one
worker, a container stop kills the job mid-stage: `worker.py:6` says it "stops cleanly after the current stage
transaction", but the stop flag is only looked at between jobs. No test touches `claim`, heartbeats or retries.

### MEDIUM

**M1. "not stated" is written where the code simply did not read.** `backend/app/pipeline/s8_extract.py:199, 279, 314, 323`.
`reason = "not stated"` for every accused not sent up, `person_name = "not stated"` for every custody and medical
row, `maker = "not stated"` when a regular expression fails. The design keeps "not stated" for a paper that is
silent. The module docstring (line 5-6) says an unreadable field "is NOT filled". The end-to-end test asserts the
defaulted value (`test_pipeline_e2e.py:195`).

**M2. Invented values in "as written" columns.** `s9_seizure.py:33, 87`; `s5_boundaries.py:113`.
The memo-number pattern has no boundary after "no": "panchnama not signed" gives memo number `t`. When nothing is
read the memo number becomes `[not stated] book N p. S` and the FIR number `[not stated]`; every report whose FIR
number was not read is then filed under ONE shared FIR, and a supplementary report is linked to "the earliest
report" of that pseudo-FIR.

**M3. Dates and original/xerox marks are taken from the wrong place.** `s5_boundaries.py:142` (report date = first
date on the start page), `s8_extract.py:158-160, 247-250` (forwarding date, FIR date = first date in the span),
`s10_handover.py:55` with `values.py:150-164` (a supplied paper is marked `original` if the word "original" occurs
anywhere in its first 3000 characters: "The original complaint was lodged" gives original). The report date feeds
`check_broken_chain` and the "statement after report" issue; the copy mark is printed in the register and grades
conflicts.

**M4. Cues that are not in the specification, under a header that says none were added.**
`backend/app/rules/segment_cues.yaml:4-6, 169`; `docs/BUILD_STATUS.md` step 11; `CLAUDE.md` notes.
Not found anywhere in the PDF text: `charge-sheet no`, `statement of the accused`, `further charge sheet`, `p.s.`,
`dist.`, `f.i.r. no`, `final report no`, and the item words `c.d.`, `compact disc`, `pendrive`, `laptop`, `chq`,
`minutes book`, `statement of account`, `pass book`, `e-mail` (command 5). They are sensible; they are also
exactly "added from memory of how Indian charge sheets look". The test named "...no indic cue was invented"
(`test_rules.py:111`) checks only that cues are ASCII.

**M5. The seizure list is read from M23 only.** `backend/app/pipeline/s9_seizure.py:80`. `CLAUDE.md` and section 9.8
say M10, M23 and M25. M10 goes to `charge_sheet_property`, M25 to `custody_movement`; neither reaches
`seized_item`, so neither is tallied. Never written by any code (grep): `seized_item.is_not_specified`,
`pages_stated`, `seizure.by_other_agency`, `parent_item_id` (the cheque-book children), `charge_sheet_change`,
`item_cheque` and the other type tables except `item_physical`, the person tables. `BUILD_STATUS.md` step 15 is
marked DONE (logic) and does not say this.

**M6. Tests that pass without proving the rule.**
* `test_pipeline_e2e.py:255-262`: the pass-4 / rejected-pair check sits inside `if contract["tally_status"] ==
  "PROBABLE"` (the item is NOT_SUPPLIED in this fixture, so the block never runs) and its assertion accepts three
  of the six statuses.
* `test_core_schema.py:298`: `constraint in str(err.value)` is a substring test. `tally_check` also matches
  `tally_check1..4`, `segment_status_check` matches `segment_status_check1`, `charge_sheet_check` matches
  `charge_sheet_check1`, and E16 asserts the shortened `handover_item_item_kind`, which matches the foreign key
  name too. "Each refused by the named constraint" is not what is asserted.
* No test for: pass 2, the PARTIAL logic of s11, `set_partial`, `reject_match` through the service, near
  duplicates, MISFILED suggestion, `expand`, LIKE escaping, per-accused view, reopen, job retry / stale claim,
  re-running phase 2 after a person's work, two cases in one tally run.
* Prompts Gate 3 ("every new table has at least one refusing test"): 12 refusing cases for 47 new tables
  (`test_rules.py:243-256`). Step 3 is marked DONE. Gate 2 asks for a pasted diff against Appendix D; none is in
  `docs/evidence/`.
* The T tests and several E tests only pass in file order (command 8).
* Every pipeline assertion rests on one 12-page bundle typed to fit the rules, confirmed wholesale by
  `confirm_all`.

**M7. The documents report work that had not happened.**
`docs/BUILD_STATUS.md` step 23 ("Two independent reviews: docs/reviews/"), `docs/BUILD_LOG.md:147-151` ("What was
done about each finding is in docs/reviews/RESPONSE.md"), `docs/SECURITY.md:72-73`, `README.md:26, 86`: the folder
was empty when this review started. `docs/FRONTEND_NOTES.md` is cited in four files and does not exist.
`pipeline/ocr/align.py:2` cites `tests/test_ocr_align.py` (no such file). `deploy/nginx.conf:3` cites
`deploy/nginx.prod.conf` (the file is `server.prod.conf`). `db/session.py:1` says every query is "never
string-built" while table names are formatted into SQL in `s8_extract.py` and `services/evidence.py` (from an
allow-list, so not an injection, but not what the sentence says).

**M8. nginx drops the Content-Security-Policy and the other security headers on the app itself.**
`deploy/alip-locations.conf:8-13, 28-29`. WOULD FAIL (silently). nginx inherits `add_header` from the outer level
only when the location has none of its own. `location /` and `location /assets/` each add `Cache-Control`, so
`index.html` and every script are served WITHOUT the CSP, `X-Frame-Options`, `nosniff` and the rest. API
responses keep theirs because the API sets them itself. `docs/SECURITY.md:37` relies on that CSP.
Fix: repeat the headers in each location (an include file) or use `map` + one `add_header` level.

**M9. A status can name a report of another case.** `backend/app/services/review.py:213-239`. `other_charge_sheet_id`
is never checked against the case. Probe 7 block K: accepted. It leaks the existence and label of another case's
report into this case's grid.

**M10. A scanner's hidden text layer is trusted as "the typed copy".** `pipeline/ocr/engines.py:74-81`,
`pipeline/common.py:69`. Any page with 20 characters of embedded text gets a `pdftext` reading with confidence
100 that outranks both OCR engines for every rule stage. Scanned bundles commonly carry a poor OCR layer from the
scanner. Decision D-03 covers re-typed PDFs only. RISK, not reproduced (no scan available).

**M11. A rejection is not remembered, and phase 1 cannot be run again.** `services/review.py:123-135`,
`pipeline/s7_segments.py:77-91`, `pipeline/s5_boundaries.py:91-93`. A rejected span is deleted (with its `review`
rows); if stage 7 runs again (job retry, stale re-queue) the same suggestion returns. Conversely there is no
route to re-run stages 5 to 7: after a person adds a report by hand because the rules found none, no cue spans
are ever suggested for it and every page stays X99.

**M12. Supplementary pages of one kind are fused into one supplied item.** `pipeline/s7_segments.py:187-188`,
`s10_handover.py:49-71`. Three cheques on three consecutive pages become one span and one `handover_item` whose
identifiers are all three numbers. Together with C1 it over-matches; it also hides which page holds which paper.

**M13. Page-number reading takes any bare number.** `pipeline/s1_ingest.py:64-65, 80-94`. A top line "2002" is printed
page 2002 at "confidence" 0.90; "Total   4500" is page 4500. The confidences are constants, not measurements. An
offset issue is raised afterwards, so this is noisy rather than silent, but `printed_page` drives index
resolution.

### LOW

**L1.** `s3_compare_ocr.py:27, 58`: more than 400 disagreements on a page are cut off; digit ones beyond the cut get no
issue unless the page also falls under the poor-page threshold.
**L2.** `rag/retrieval.py:95-104`: the exact boost matches the header (case label, file name, "p.N") and overlap text;
`LIMIT 200` has no ORDER BY, so "none is missed" is not true for a common number. `rag/chunking.py:183-186`: the
zero-loss check compares the units before splitting, not the leaves that were stored (the splitter itself lost
nothing in 300 random cases).
**L3.** `s11_tally.py:224-235`: for a PROBABLE line with several kept references and no new hit, `_lead` returns
`pass_no` and `similarity` NULL; if `kept[0]` is not the stored lead the UPDATE erases the score. Not reproduced
(row order happened to agree). The reference query has no ORDER BY.
**L4.** Core views at head: `v_seizure_supply_register` counts REJECTED and PROBABLE references in `where_found` and
`references_shown`; `check_identifier_conflicts_open` / `check_summary` still join decisions without the case.
The application uses its own views, but the core ones remain queryable and are named in the specification as
"the views the lawyer reads".
**L5.** Stale issues are never closed: dedupe keys contain counts or page numbers (`s1_ingest.py:153`,
`s2_ocr.py:100`, `s4_index.py:104`), so each re-run after a correction adds a new open issue beside the old one.
**L6.** `s2_ocr.py:85`, `s7_segments.py:206-207`: a page on which no engine read a word (a photograph, handwriting) is
suggested as X02 "blank page".
**L7.** `0002_seed_segment_codes.sql`: names of M11, M12, M15 are generalised from chapter 11 ("Written complaint
(6/6/2002)", "Complaint schedules A-L", "... RBI / SEBI / fund-trustee witnesses"). Reasonable, not stated.
**L8.** `routes_admin.py:152-153`: the law "verified" flag is set by the administrator role; the rule says "until a
lawyer confirms". `services/books.py:83`: the original is moved into place before the transaction commits (an
orphan file if the commit fails).
**L9.** Failed-job events carry the stage recorded at claim time (`runner.py:164`): the foreign-key failure in
`extract` was logged as stage `start`.
**L10.** Operational items, none run by anyone:
* RISK `docker-compose.yml:20` + `backend/Dockerfile:24`: `rapidocr>=3.0` fetches its models on first use and
  writes them under the package folder; the container is `read_only` and not root. The network named `internal`
  is not `internal: true`, so the download itself is possible, which the privilege rule forbids
  (`docs/SECURITY.md:55` admits the download, not the read-only conflict). [behaviour of the library not verified
  here]
* `docker-compose.yml:62-64`: the worker health check tests that `/proc/1/cmdline` exists. It can never fail.
* RISK `docker-compose.prod.yml:20`: `!override` needs a recent Docker Compose (2.24 or later).
* RISK `deploy/server.prod.conf:6-7`: `server_name ALIP_SERVER_NAME` is a placeholder in a mounted file; the ACME
  root `/usr/share/nginx/acme` does not exist in the image.
* RISK `backend/requirements.lock`: frozen on Windows / Python 3.13.13; the image and CI use Python 3.12. OCR and
  embedding packages are unpinned (admitted in the Dockerfile).
* RISK no `.dockerignore`: the web build context is the repository root (spec PDF, `backend/.venv`, embedded
  database folders on a developer machine).
* `deploy/backup.sh:26-29`: the plain dump and the plain data tar sit in the host temp folder before encryption;
  AES-CBC without authentication; `restore_test.sh:15` ignores `BACKUP_DIR`. The scripts otherwise look
  workable.
* Image tags (`pgvector/pgvector:0.8.0-pg16`, `python:3.12-slim-bookworm`, `node:22.12-alpine`,
  `nginxinc/nginx-unprivileged:1.27-alpine`) were not checked against the registry.

---

## (c) Claims checked and found TRUE

* `0001_core.sql` is Appendix C verbatim apart from the two stated edits (command 4). 25 tables, 17 views.
* Seed: 54 rows, 47 M + 7 X, 33 required, form columns M04 to M08 and M10, 13 supplied codes; part numbers equal
  the "v3 part" row of every code in chapter 11.
* T1, T1b, T1c, T1d, T2, T3, T5, T4, T4b, T4c, T6, T6b to T6e, T7, T7b, T7c expectations in `test_core_schema.py`
  equal the Appendix D logs (fixtures rebuilt, as the file says). The 18 constraint names are those of the log
  (with the substring weakness of M6).
* Later migrations change two core rules, both declared: `page_ocr_engine_check` widened by `pdftext` (D-03) and
  the `conflict_decision` unique key replaced by a case-scoped one (D-07). No other core CHECK, UNIQUE or view
  is dropped. Added rules mean the specification's own sample rows no longer load at head (admitted in
  `CLAUDE.md`).
* `0008_law.sql`: all 42 rows equal Appendix A.2, A.3, A.4 (CrPC to BNSS, Evidence Act to BSA, IPC to BNS), all
  `verified = false`; the export prints `[verify]`.
* No DUPLICATE status anywhere; one tally line per seized item is kept by the unique index; an item found in two
  places gets two references and one line (end-to-end test and probe).
* Pass 4 never writes MATCHED; the database refuses a machine `confirmed_by` on spans, extents, tally, conflicts.
* No code confirms a span or a boundary. Nothing defaults to MISSING.
* Nothing opens media: uploads must be PDF, and only PyMuPDF page text and page images are read.
* Citations use file pages throughout (`page_ref`, `page_start`, `pages_label`); printed pages are kept apart.
* Every search query carries the case filter; LIKE patterns escape `\`, `%` and `_`; another case sees no hits.
* Running the tally twice with nothing new changes nothing (probe 7, J).
* OCR rows are insert-only (ON CONFLICT DO NOTHING plus trigger); duplicate pages are linked, no page row deleted.
* `pytest` 122 passed, `ruff` clean, `mypy` clean, as the documents say.
* `BUILD_STATUS.md` is honest that no OCR engine, no Docker, no semantic model and no real case paper was run.

---

## (d) What was NOT reviewed

* `frontend/` (excluded), `backend/.venv`.
* `0005_extraction.sql` column by column; `0007_rag.sql` in full.
* `app/core/security.py`, `app/core/audit.py`, `app/cli.py`, `app/logging_setup.py`, `routes_auth.py`,
  `routes_admin.py` bodies, the rate limiter: authentication, sessions, CSRF and the audit chain were left to the
  security review.
* `backend/scripts/*`, `backend/alembic/*` beyond their existence, `docs/api/openapi.json`, `docs/RUNBOOK.md`,
  `docs/ENVIRONMENT.md`, `docs/recon/v2_recon.md`, `docs/schema_gap.md`, `docs/v2_migration_options.md`,
  `docs/VERIFICATION_GUIDE.md`.
* Chapters 1, 2, 5 to 8, 10, 12 to 14, 18 to 23 and Appendices B, E, F of the PDF were not read line by line, so
  conformance of the extraction tables to chapters 12 and 13 is unchecked.
* Nothing was run in Docker, with a real OCR engine, with bge-m3, or on a real charge sheet. The ALIP v2 tools
  were not called. Concurrency findings (H9) are from reading the code, not from running two workers.
* Library behaviour marked [not verified] (RapidOCR model download, registry tags) was not checked.
