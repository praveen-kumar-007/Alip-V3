# Verification guide: how to check that the work is correct

For a reviewer (a person or an agent) who did not build this. Every claim in `BUILD_STATUS.md` maps to a command
or a file to read. Do not trust the reports: run the command, read the output.

All commands run from `backend\` on Windows with the project's own environment
(`.venv\Scripts\python.exe`); on Linux use `.venv/bin/python`. No Docker is needed. The tests start an embedded
PostgreSQL 16 with pgvector by themselves.

## 1. The whole suite

```
.venv\Scripts\python.exe -m pytest                       expect: 137 passed  (about 1 minute)
.venv\Scripts\python.exe -m ruff check app tests scripts  expect: All checks passed!
.venv\Scripts\python.exe -m mypy app                      expect: Success: no issues found in 54 source files
```

If a count differs from `docs/evidence/backend_pytest.txt`, something changed since the log was written:
find out what before going on.

## 2. Claim by claim

| Claim | Command (add to `python -m pytest`) | What to read in the test |
|---|---|---|
| Core = Appendix C: 25 tables, 17 views, 54 codes, 33 required | `tests/test_core_schema.py -k counts` | the test runs at revision **0002**, i.e. the core alone |
| T1–T7 equal the Appendix D logs | `tests/test_core_schema.py -k "T1 or T2 or T3 or T4 or T5 or T6 or T7"` | compare each expected value with the PDF, pages 62–63 |
| E1–E18 refused by the intended rule | `tests/test_core_schema.py -k test_E -v` | 18 cases; each asserts the constraint **name** from the Appendix D log |
| The core file is verbatim | open `app/db/sql/0001_core.sql` beside PDF pages 59–61 | two edits only, both stated at the top of the file |
| Identifier normalisation | `tests/test_domain.py` | `016105` = `16105`; `No. 984100` = `984100`; written form kept |
| The whole pipeline, with the gates | `tests/test_pipeline_e2e.py -v` | one story; read it top to bottom, it is the specification in executable form |
| Nothing is confirmed by code | `tests/test_rules.py -k database_refuses -v` | statements sent straight to the database |
| Offsets change inside a file (Navsari shape) | `tests/test_rules.py -k offset` | synthetic rows, the numbers of chapter 4 |
| Digit disagreement always has an issue | `tests/test_pipeline_e2e.py` (Step 7 block), `test_core_schema.py -k E6` | |
| Found in both places, counted once | `tests/test_pipeline_e2e.py` (supplementary block), `test_core_schema.py -k T6` | |
| Semantic match never MATCHED without a person | `tests/test_rules.py -k semantic` | |
| Conflicts graded, decided per case, never merged | `tests/test_rules.py -k T7` | |
| Roles, CSRF, lockout, case isolation | `tests/test_api_security.py -v` | |
| Audit log cannot be edited | `tests/test_api_security.py -k audit` | UPDATE, DELETE, TRUNCATE each refused |
| Originals and OCR rows cannot be changed | `tests/test_api_security.py -k stored_original` | |
| Schema size at each revision | `type ..\docs\evidence\schema_counts.txt` | regenerate with the snippet in `BUILD_LOG.md` section 2 |

## 3. Checks a test cannot make for you

1. **Mutation check.** Pick a rule, break it, and see a test fail. Examples that should each turn the suite red:
   change `is_required` of `M29` to true in the seed (expect the count test to fail with 34); remove the `raise_issue` call for digit disagreements in
   `s3_compare_ocr.py` (expect a database refusal); delete the `confirmed_by` CHECK on `segment_span` in
   `0004_bundle.sql` (expect `test_the_database_refuses` to fail). Restore the file afterwards.
2. **Read the rule data.** `app/rules/segment_cues.yaml`: every English cue must be findable in the "Textual cues"
   row of that code in chapter 11 of the PDF. The Hindi / Marathi / Gujarati lists must be empty.
3. **Read the law table.** `app/db/sql/0008_law.sql` against Appendix A (PDF pages 51–52): every pair must match
   the appendix and every row must have `verified` false.
4. **Look for what is not there.** `grep -rn "anthropic\|openai\|requests\|httpx\|urllib" app/` should find no
   network client in the application. `grep -rn "DUPLICATE" app/` should find only comments saying it does not exist.
5. **Look at the demo.** `.venv\Scripts\python.exe scripts\devserver.py --fresh`, then
   `cd ..\frontend; npm run dev`, sign in as `reviewer`. Open the synthetic case. Try to mark the book finished
   (refused, with the reason). Set a status to MISFILED without naming the other report (refused, rule
   `segment_status_check`). Open Issues: the cheque number 984100 / 984106 is waiting for a person.

## 3a. The deployed system

```
set ALIP_SMOKE_URL=https://187.126.118.17:8300   set ALIP_SMOKE_USER=...   set ALIP_SMOKE_PASSWORD=...
backend\.venv\Scripts\python.exe deploy\vps_smoke.py
```

It uploads a synthetic bundle made of page IMAGES (so the server's OCR must read it), confirms as a person would,
runs the second phase and a supplementary upload, and prints what the server produced. Compare with
`docs/evidence/vps_smoke_run.txt`. Expect: two readings per page from `tesseract` and `paddle`; an index of 6 rows
with serial 4 repeated and 5 missing; one report suggested; the cheque `SUPPLIED / IN BOTH PLACES` with a xerox in
the bundle and an original in the supplementary book; the letter "supplied but not listed"; `audit chain intact`.
On the server itself, as root: the API's database role is refused `ALTER TABLE alip.audit_log DISABLE TRIGGER ...`.

## 4. What cannot be verified here at all

* Anything about real charge sheets: none has been processed.
* The OCR engines, bge-m3, Docker and nginx run only on the server (section 3a), not on the build machine. The backup and the restore have not been run anywhere.
* CI: the repository has not been pushed.
* Screens: no screenshot was taken and no browser was driven by the builder (see `FRONTEND_NOTES.md`).

A reviewer who reports any of these as "verified" is wrong.

## 5. Using the verification prompt (V) of the prompts file

Open a fresh session, paste prompt **V** with the step name, and point it at this guide and at
`docs/reviews/`. For steps whose gate needs real papers (5, 6, 8, 9, 11, 12, 14, 15, 21), the honest result today
is "NOT CHECKED: no real case loaded", not a pass.
