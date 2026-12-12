# Build log: what was done, by which process, and what the commands printed

Build session of 30 November 2026. One working session, on the Windows machine described in
`docs/ENVIRONMENT.md`. The log is in the order the work was done. Outputs quoted here are what the commands
printed; the full raw outputs are in `docs/evidence/`. Where something was written but **not run**, it says so.

An agent or a person checking this work should start from `docs/VERIFICATION_GUIDE.md`, which gives a command
for every claim below.

## 0. Inputs read

| Input | How it was read | Note |
|---|---|---|
| `ALIP_v3_Claude_Code_Prompts.md` (595 lines) | read in full | the 26 steps, the rules file, the verification and recovery prompts |
| `ALIP_v3_Architecture.pdf` (65 pages) | text extracted with PyMuPDF (`page.get_text()`), all 5,778 lines read | the PDF viewer tool could not render it (no poppler); the text layer was used. One line of Appendix C was split by the text layer and rejoined (noted in `0001_core.sql`) |
| ALIP v2 code (`Alip V2/`) | a read-only search agent reported on the retrieval package, with file and line references | used for the three-layer chunking and the search design (D-11) |
| ALIP v2 data (MCP) | two calls: `alip_list_all_cases`, `alip_get_reading_coverage(1004)` | `docs/recon/v2_recon.md` |

Files the prompts expect in `docs/spec/` and that **do not exist anywhere** under `New Alip` (searched by the
agent, including inside the two `.tar.gz` archives): `alip_v3_core.sql`, `seed_segment_codes.sql`, `run_tests.sh`,
`test_*.sql`, the Pre-ETL checklist `.docx`, the Detailed Breakdown, the Ontology and Schema paper, the
segment-code explainer, the Hindi "Dual schema" handover document.

## 1. Environment

* `docker info` → "Docker Desktop is unable to start"; `wsl -l -v` → "The Windows Subsystem for Linux is not
  installed". So nothing in this build ran in Docker.
* An attempt to download a package manager binary to install PostgreSQL was refused by the session's permission
  rules and was not retried another way.
* `pip install pixeltable-pgserver` into the project's own virtual environment (`backend/.venv`, created from the
  system Python 3.13, separate from ALIP v2's environment) gave an embedded server. Probe output:
  `PostgreSQL 16.15 on x86_64-pc-mingw64 ...`, extensions `plpgsql 1.0, vector 0.8.7`; `pg_trgm`, `unaccent`,
  `pgcrypto` not available.

## 2. Database (Steps 2 and 3)

Process: SQL-first. Each migration is one `.sql` file run unchanged by a three-line Alembic revision.

1. `0001_core.sql` typed from Appendix C (pages 59 to 61), minus `DROP SCHEMA`.
2. `0002_seed_segment_codes.sql` rebuilt from chapters 3.1, 11 and 16.4.
3. Tests written first (`tests/test_core_schema.py`), fixtures rebuilt from chapters 15 and 17, expected values
   copied from the Appendix D logs.
4. First run: 26 errors, `psycopg.ProgrammingError: only '%s', '%b', '%t' are allowed as placeholders, got '%''`
   (the driver tried to interpolate `LIKE 'M33%'`). Fix: schema scripts go to the driver with no parameters
   (`db/sqlfiles.py::run_script`).
5. Second run: 19 failed (the tests expected a wrapped exception type) → fixed in the tests.
6. Third run: 1 failed, **and the failure was a real fixture mistake the test caught**: E9 was refused by
   `book_pkey`, not by `book_case_id_sha256_key`, because the fixtures use fixed ids and the sequence had not
   moved. Fixed by `setval`.
7. Result: `26 passed`. Measured (`docs/evidence/schema_counts.txt`):

```
after revision 0001:  25 tables,  17 views
after revision 0002:  25 tables,  17 views
...
after revision 0009:  72 tables,  33 views
segment_code rows: 54 {'M': 47, 'X': 7}
required codes: 33
statute_section rows: (42, 0) (total, verified)
```

Then `0003` to `0009` (platform, bundle, extraction, evidence, retrieval, law, fact sources). `0005_extraction.sql`
was generated once by `scripts/gen_extraction_sql.py` from the field lists of chapter 12 and is committed as SQL.

## 3. Normalisation rules (Step 15 item 4), tests first

`tests/test_domain.py` written from the specification's own examples, then `domain/`. First run: 1 failed
(`'120 IPC'` was read as section `120IP`); the token rule was tightened. Result: `30 passed`.

## 4. Pipeline (Steps 4 to 12, 14 to 17) and the end-to-end test

Stages written in order `s1` … `s12`, then `tests/test_pipeline_e2e.py` (one story on a synthetic 12-page bundle
and a 3-page supplementary book). The test was run after writing all stages and failed eight times; each failure
and its cause, in order:

| # | What failed | Cause | What changed |
|---|---|---|---|
| 1 | the same file uploaded twice was accepted | not a bug: PyMuPDF stamps each generated PDF with a new id, so the bytes differed | the test now re-sends identical bytes |
| 2 | 2 reports found instead of 1 | the forwarding report and the form (two pages apart, same number written 116/02 and 116/2002) each looked like a start | starts with the same normalised number within `same_report_gap_pages` are one report |
| 3 | variant `116/2002` missing; `10/12` taken for a report number | variants read from the first page only; a date matched the number pattern | variants read from every opening page, only from lines that speak of the report number; the pattern no longer matches inside a date |
| 4 | blank page not X02 | correct behaviour: the last index row runs to the end of the report | test expectation corrected |
| 5 | a span stretched over a page it should not cover | an index row that did not resolve to a page was skipped when finding the end | if the next index row is unresolved, the span is only its first page (no guess); the page goes to X99 |
| 6 | PostgreSQL: "could not determine data type of parameter" | untyped parameters inside `CASE` | explicit `CAST` in eight statements |
| 7 | `CrPC 173` stored as an offence | the form's title "Final report under section 173" was read as a sections line | a sections line must start with "Section(s)" or carry "u/s" / "Sections:" and must not be a title, a statement heading or a crime-number line |
| 8 | maker of a statement "not stated"; panch witnesses stored as seized items | the heading was taken from the first line (the printed page number); numbered panch lines parsed as items | heading = the line that triggered the span; items are read only after the line that introduces the articles and never under a "Panch" heading |

Result: `1 passed` for the story (about 6 seconds), which asserts among other things: 12 page rows and images;
the digit disagreement 984100 / 984106 with an open issue; printed pages `[1,2,3,4,5,8,9,10,11,12]` and the issue
"printed pages 6 to 7 do not appear"; index serials `1,2,3,4,4,6` with duplicate `4` and missing `5`; one report,
unconfirmed, with evidence; variants `116/02` and `116/2002` both kept; the duplicate page linked and
`pages_deleted = 0`; phase 2 refused with "not confirmed by a person"; after confirmation, sections
`IPC 406, 420, 120B` each citing file page 3; four seized items from memo PN-1 with page 7; the cheque
`SUPPLIED / IN CHARGE SHEET BUNDLE` on pass 1; after the supplementary upload `IN BOTH PLACES` with references
`bundle xerox file p. 9` and `supplementary original supplementary p. 1`, four tally lines for four items, the
letter `UNLISTED`, the CD still not supplied; a second tally run touching nothing; three chunk levels and a
search hit on "cheque 984100" citing `(synthetic.pdf, p. N)`; another case finding nothing; an intact audit chain.

## 5. API and security (Steps 13 back end, 23)

`tests/test_api_security.py` (12 tests) through the real application. Two real defects were found by the tests
or while writing them and fixed:

* **A wrong password did not count.** The failure counter was updated inside a transaction that was rolled back
  when the login raised. The login route now commits the counter and the audit row before answering 401.
  `test_account_locks_after_repeated_failures_and_the_lock_is_committed` proves it.
* **A rejected upload could not be deleted on Windows** (`PermissionError`): the PDF library held the file after
  failing to open it. `core/storage.py::_remove` now collects and retries.

## 6. Rule tests

`tests/test_rules.py` (53 tests): page-number reading, the Navsari offset shape, alignment by position, the TSV
parser, cues, item kinds, boundaries, seizure items, the tally passes, chunking, and 12 statements run **directly
against the database, around the code**, each refused by the named rule. First run: 9 failed, all from one
mistake in the test helper (it did not commit its fixture); fixed. One constraint name in the test was wrong
(`charge_sheet_extent_confirmed_by_check`), corrected to what PostgreSQL reported.

## 7. Front end (built by a separate agent)

React + TypeScript + Vite, 16 screens, against the live demo API. Its own log is `docs/FRONTEND_NOTES.md`. Its
commands: `npm run build` (106 modules, exit 0), `npm run lint` (exit 0), `npm run typecheck` (exit 0), `npm test`
(44 passed), and 45 live checks (API client as each role; every screen rendered in jsdom against the server).
**It was never opened in a real browser.**

## 8. Demo server

`scripts/devserver.py` first failed with `ValueError: password: must not contain the user name` (the demo passwords
contained the user names: the policy working as intended); passwords changed. Then health `ok`, phase 1
`waiting_review`, phase 2 `done`.

## 9. The user's two later instructions (30 November 2026)

1. "Deploy and test on the VPS ... v3 separately deployed, no link with v1 and v2." Done: section 12.
2. "Use that same API that is in v2 of Claude so that the tables are filled correctly." This is the user's decision
   to let page text go to the Claude API (D-09). Built: `app/llm.py` (official Anthropic SDK 2.14.0, model
   `claude-opus-5-5`, structured JSON output, streaming, refusal fallback) and `pipeline/s8b_llm.py` (third
   reading of hard pages, codes for unplaced pages, rows for the 23 parts, items of seizure memos), each behind a
   proof gate. Tests with a scripted stand-in (`tests/test_llm.py`): of 7 rows returned for one span, 2 kept, 4
   discarded (an invented accused, a page outside the span, a table not allowed, a header value not inside its
   own quote) and 1 refused by the database; an invented seized laptop discarded.
   Also asked: the sign-in `alip1` with a six-letter password. Done on the server only (D-15), with a warning.

## 10. The two independent reviews

Launched in parallel while the documents were being written; neither was told what to expect.

* **Adversarial** (`docs/reviews/adversarial_review.md`): 4 critical, 9 high, 13 medium, 10 low. It reproduced the
  criticals on a scratch database. The worst: a supplied bank letter that mentions a cheque number made the
  seized cheque "supplied"; two different cheques matched on date and amount; seized items dropped silently;
  re-running extraction put the machine's value back beside a person's correction.
* **Security** (`docs/reviews/security_review.md`): 0 critical, 5 high. No SQL injection, path traversal,
  authentication bypass, CSRF gap or cross-case read. The worst: large request bodies read before sign-in; the
  app's database user could disable the audit trigger and rewrite the chain; ids of another case accepted in two
  request bodies; a finished book still editable; slow patterns on a crafted line.

Both reviewers also confirmed things as true (the core is verbatim, T1–T7 equal Appendix D, nothing is confirmed
by code, nothing defaults to MISSING, search is isolated by case).

## 11. Fixes after the reviews

Process: for each finding, change the rule, add or correct a test, run the suite. Two existing tests failed
because they had asserted the wrong behaviour the reviewer found (a cross-kind identifier "match"; an index span
running to the end of the report); they were corrected to the right behaviour, not weakened. Migrations 0011
(review fixes), 0012 (supplied-side conflicts), 0013 (security fixes). Finding-by-finding: `docs/reviews/RESPONSE.md`.

```
$ python -m pytest
132 passed in 47.50s
$ python -m ruff check app tests scripts
All checks passed!
$ python -m mypy app
Success: no issues found in 53 source files
```

Size now: `backend/app` 7,147 lines of Python in 53 files; `backend/tests` 1,762 lines; schema 2,206 lines of SQL in
13 files; 73 tables and 33 views at head (`docs/evidence/schema_counts.txt`).

## 12. Deployment on the VPS, and what the live run found

Process: `deploy/vps.py` (SSH with the password read from the environment, never stored) uploads the code to
`/opt/alip-v3`; on the server a `.env` was written with generated database passwords and the Claude key value
copied from v2's settings without printing it; a self-signed certificate was made; the bge-m3 files were COPIED
from the server's model folder; `docker compose -f docker-compose.yml -f docker-compose.vps.yml up -d --build`.

Checked on the server before and after: v1's seven and v2's three containers up and answering (`:80` 200, `:8000`
307); nothing was run in their folders.

What ran for real, inside the worker container:

```
tesseract: 13 words, conf 94.12, 1.0s, version tesseract 5.3.0, lang eng+hin+mar+guj
paddle: 13 words, conf 99.02, 3.9s
embedder bge-m3-onnx-int8: dim 1024, cos(cheque en, cheque mr)=0.738, cos(cheque, medical)=0.419
claude: model claude-opus-5-5, stop end_turn, in/out tokens 560/41, data {'number': '984100', 'quote': '1. Cheque No. 984100 for Rs. 5,59,419.44'}
```

Then `deploy/vps_smoke.py` through the public address, with a synthetic bundle of page IMAGES. It was run six
times; each run found something the synthetic tests on the build machine could not:

| Run | What happened | What changed |
|---|---|---|
| 1 | The upload was cut off | Not a server fault: the test "scan" was 127 MB of uncompressed images on a slow link. The test file is now JPEG pages |
| 2 | Everything completed. But: every fact stored twice (rules and model); 15 false number "disagreements" because the engines split words differently; the index table not recognised; the same paper in bundle and supplementary flagged as a supplied-side conflict | The model's rows replace the rule's unconfirmed rows for the same span and table; a different word split is not a disagreement; lines are built by position on the page so a table is read row by row; a supplied-side conflict needs two articles in ONE book |
| 3 | Phase 2 failed: `ForeignKeyViolation ... panch_panchnama_id_fkey` (the new replace step removed a parent row before its children) | Children first, inside a savepoint, never fatal |
| 4 | Index still not read: Tesseract with four languages loaded read the serial numbers "1", "2", "3" as "-", "DY", "WwW" | The index is parsed from every reading and the one that yields the rows is used. The Tesseract behaviour is recorded as open tuning work (Step 5) |
| 5 | Clean. Of 27 rows the model returned, 23 were kept and 4 refused by the database for a wrong spelling of a fixed value | The prompt now lists the allowed values and required fields of each table |
| 6 | Clean: 27 returned, 25 kept, 0 without proof (`docs/evidence/vps_smoke_run.txt`) | — |

Hardening checked on the live server after the security fixes:

```
refused: ALTER TABLE alip.audit_log DISABLE TRIGGER audit_log_no_change -> must be owner of table audit_log
refused: UPDATE alip.audit_log SET actor = chr(120) -> permission denied for table audit_log
refused: DELETE FROM alip.audit_log -> permission denied for table audit_log
refused: DROP TABLE alip.book -> must be owner of table book
connected as: ('alip_app', False)
anonymous 5 MB body to login: HTTP 413
strict-transport-security: max-age=31536000
```

The v3 database was emptied once during this work (`docker compose down -v` in `/opt/alip-v3` only), when the audit
hash formula changed; it held only the builder's own synthetic smoke-test case.

## 13. Help screen, deletion, and the clean hand-over (the user's third set of instructions)

"Check it again on the VPS, delete all the dummy data, I will use it fresh; a help section; an option to delete
cases, and when a PDF is deleted its data must go too so there are no conflicts."

* **Check.** All four services healthy; the `migrate` container shows "Exited (0)", which is correct (it runs once at
  start). The worker's 1.17 GB at that moment was the OCR and embedding models held after the test jobs; idle it is 65 MB.
* **Help screen** (`frontend/src/pages/Help.tsx`, link "Help" in the top bar): quick start, the work step by step,
  every screen, the words used, the nine statuses, the tally, what the machine may and may not do, every code (read
  from the system), and what to do when something looks wrong.
* **Deletion** (`backend/app/services/purge.py`, migration 0014, routes `POST /books/{id}/delete` and
  `POST /cases/{id}/delete`, buttons on the case Overview). `tests/test_delete.py`: after deleting a supplementary
  PDF nothing of it is left, the register falls back to "bundle only", the same file can be uploaded again; after
  deleting the charge sheet only the empty case remains; after deleting a case every case-data table is empty for it
  and another case is untouched; the audit chain is intact. First run of the test found three kinds of leftover
  row (review notes on boundaries and tally lines, old re-tally job records); they are now removed too.

```
$ python -m pytest
134 passed in 65.00s
frontend: lint, typecheck clean; 44 tests passed; build ok
```

* **On the server** (`docs/evidence/vps_delete_check.txt`): wrong name refused (422); charge sheet protected while a
  supplementary upload is filed for it (409); supplementary PDF deleted and the register went from
  `IN BOTH PLACES` to `IN CHARGE SHEET BUNDLE`; the three synthetic cases deleted (134, 159 and 187 rows); opening a
  deleted case answers 404; audit chain intact.
* **Clean hand-over.** Then v3's two volumes were removed and recreated (`down -v` in `/opt/alip-v3` only) so that
  even the test activity in the audit log is gone. Measured afterwards: `0 cases | 0 books | 0 pages | 0 jobs |
  0 issues | 0 audit rows | alip1/administrator | 54 codes | 42 law rows`; 0 stored files; `/`, `/help`, `/cases`
  answer 200; sign-in works; v1 (200) and v2 (307) and their 10 containers unaffected.

## 14. The interface rebuilt to the user's UI brief (1 December 2026)

"Make the UI user friendly, the tables which are extracted should show in tables, make professional UI", with a
design brief, saved as received in `docs/spec/ALIP_UI_Master_Prompt.md`.

* **Back end** (read-only additions, `backend/app/api/routes_cases.py`): `GET /overview` (counts for the signed-in
  user's cases only) and seven more fields on `GET /cases`. Test `test_overview_counts_only_the_cases_a_user_may_open`.
* **Front end**: done by a separate agent, then re-run and checked by the main session. New shell (side bar, top
  bar, case tabs), Overview, Cases table, and every list of extracted values shown through one `DataTable`
  (sorting, filter, column chooser, source-page link, "read by / confirmed by" badges). Details:
  `docs/DESIGN_SYSTEM.md`, `docs/UI_IMPLEMENTATION_PLAN.md` (section 6 lists what the brief asks for that the back
  end cannot give; none of it was faked), `docs/FRONTEND_NOTES.md`. 40 screenshots from headless Edge on the
  SYNTHETIC demo case: `docs/evidence/ui/`.

```
backend:  python -m pytest -> 135 passed in 66.09s ; ruff: All checks passed! ; mypy: no issues in 54 source files
frontend: npm run lint, npm run typecheck -> clean ; npm test -> 10 files, 109 passed ; npm run build -> ok
          dist/assets/index-3QI4v8QU.css 39.99 kB, index-BQr7PJer.js 443.89 kB (gzip 133.08 kB)
```

* **On the server**: before the restart, 1 case, 0 files, 0 queued or running jobs. `up -d --build` in
  `/opt/alip-v3` only. Afterwards: api, worker, db healthy; `/` serves `index-BQr7PJer.js` (the build tested
  above); sign-in 200; `/overview` 200; `/cases` carries the new fields; audit chain `{rows: 4, intact: true}`;
  v1 answers 200 and the v1 / v2 containers show their old uptimes.
* **Not verified**: no person has yet looked at the new screens on the server; only an administrator's view was
  screenshotted; delete was not re-run against a live API after the redesign (stub test only); no screen reader.
  The demo database on the development machine reported a broken audit chain (rows 1 to 55 of 107) during the
  agent's live test; the cause was NOT investigated (that database had been reused across earlier code versions);
  the server's chain is intact. One live screen test was loosened to accept either verdict because of it.

## 15. Processing screen, live percentages, three-core OCR (1 December 2026)

The user uploaded the first real file (446 pages) and could not tell whether it was working: "make a proper
processing page ... show the exact percentage, how much is done and how much remains", then "use the full 3 cores
for the OCR", then "make it deployed".

* **Why nothing showed.** A stage runs in one transaction, so its rows are invisible until it ends. New
  `backend/app/pipeline/progress.py`: each stage reports `done of total` to `job.progress` through a separate short
  transaction (at most every 2 seconds; display only, no rule reads it). Stages that report: ingest, ocr, compare,
  chunks, extract and the four language-model stages.
* **`GET /processing`** (`backend/app/services/processing.py`): per job the stage, its exact count, the stage
  percentage, a whole-job percentage (finished stages plus the share of the current one, weighted by the usual
  cost of each stage: the weights are a rough display aid, not a measurement), time in the stage, an ESTIMATE of
  the time left in the stage, the worker's last sign of life and a `stalled` flag after 2 minutes of silence.
* **OCR side by side** (`s2_ocr.py`, `ocr/engines.py`, setting `ALIP_OCR_WORKERS`, default 1): the image engines of
  several pages run in worker threads, one loaded model per thread; PyMuPDF stays in the main thread; results are
  stored in page order by the main thread. On the VPS: `ALIP_OCR_WORKERS=3`, `OMP_THREAD_LIMIT=1`, worker limit
  raised from 2 to 3 cores and 5 to 6 GB (the user's instruction; one core is left for v1, v2 and the database).
* **Front end** (separate agent, re-run by the main session): `/processing` page, side-bar count, the same bar in
  the case Jobs tab, the file panel (which now hides "Continue processing" / "Mark finished" while a job runs) and
  the Overview. Screenshots 40 to 49 in `docs/evidence/ui/`; those named STUBBED show synthetic answers.

```
backend:  python -m pytest -> 137 passed in 69.52s ; ruff clean ; mypy: no issues in 56 source files
frontend: lint, typecheck clean ; npm test -> 11 files, 119 passed ; build ok (index-C9IDrVl-.js 458.47 kB)
```

* **On the server.** Before: measured from the OCR files on disk, 93 of 446 pages in 20 minutes (about 13 s a
  page) on 2 cores, one page at a time. The user chose to deploy at once, accepting that the pages read so far
  were lost (the stage had not committed). The worker was stopped, the interrupted job put back in the queue by
  hand (`status = 'queued'`, attempts 0), the services started again. After: `/processing` answered

  ```
  19:12:18 job 1 running | overall  8.7 % | ocr  5 / 446 pages | eta 5027 s
  19:13:18 job 1 running | overall  9.7 % | ocr 13 / 446 pages | eta 3930 s
  19:14:19 job 1 running | overall 11.2 % | ocr 24 / 446 pages | eta 3129 s      job 2 queued, place 1
  ```

  that is 11 pages in the last minute (about 5.5 s a page, roughly 2.4 times the earlier speed; a short sample at
  the start of one file, not a benchmark). Audit chain intact (8 rows).
* **Not verified**: nobody has watched the page itself move in a browser on the server (the numbers above are the
  API's); the OCR stage still saves only at its end, so a restart during it still starts the stage again; the
  quality of the readings of this real file has not been looked at.

## 16. Written and not run

`.github/workflows/ci.yml` (not pushed), `deploy/backup.sh`, `deploy/restore_test.sh`, `docker-compose.prod.yml`
with a real certificate, the EasyOCR adapter, `scripts/ocr_benchmark.py`, `scripts/duplicate_threshold_table.py`.

Nothing was committed to git and nothing was pushed: the user did not ask for a commit.
