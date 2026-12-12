# ALIP v3: step-by-step prompts for Claude Code

How to use this file

1. Do the **Preparation** section once.
2. Paste the prompts **one at a time, in order**. Do not paste the next prompt until the **Gate** of the current one is green and you have read the report.
3. Each prompt is self-contained: it names what to read, what to build, what not to do, and what proves it is finished.
4. After every step, paste the **Verification prompt (V)** in a fresh Claude Code session. A model grading its own work in the same session is weak; a fresh session that only reads and runs is stronger.

What these prompts can and cannot do: they make it hard for Claude Code to invent things (it must read the specification, query ALIP v2, cite pages, run tests, and stop when unsure). They do not make it impossible. Your own reading of each report, and the Gates, are the final protection.

---

## Preparation (once, by you)

**P1. Put the specification into the repo.** Create `docs/spec/` and copy in:

* `ALIP_v3_Architecture.pdf` (the 65-page document)
* `alip_v3_core.sql`, `seed_segment_codes.sql`, `run_tests.sh`, and the `test_*.sql` files
* `ALIP1004_PreETL_ChargeSheet_Checklist_32.docx`
* The three earlier papers (Detailed Breakdown, Ontology and Schema, SegmentCode/Span/Status explainer)
* The Hindi "Dual schema" handover document, exported to PDF or Markdown

**P2. Check that Claude Code can reach ALIP v2.** In Claude Code run `/mcp` and confirm the ALIP v2 server is listed and connected. If it is not, fix that first; nothing below works without it.

**P3. Know the machine.** On the Hostinger KVM 4 run `nproc`, `free -h`, `df -h`. The architecture document assumes about 4 vCPU and 16 GB RAM and no GPU, which is **unverified**; the real numbers matter for OCR and embeddings.

**P4. Use Plan mode for steps 0 to 2** (Shift+Tab in Claude Code) and read the plan before approving.

---

## The rules file: paste this as `CLAUDE.md` in the repo root

```text
# ALIP v3 — rules for every session

PROJECT
ALIP v3 breaks Indian charge sheets (many reports per case, in one or many PDFs) into segment code / span / status, extracts the 23 parts, reads the seizure list from the charge sheet, takes in later "supplementary documents", and tallies what the police wrote against what they supplied.
Stack: React front end, Python FastAPI back end, PostgreSQL 16 + pgvector, Docker, Hostinger KVM 4 (about 4 vCPU / 16 GB / no GPU, unverified), GitHub.

SOURCE OF TRUTH (read before building anything)
1. docs/spec/ALIP_v3_Architecture.pdf and docs/spec/alip_v3_core.sql. If code and spec disagree, STOP and ask; do not choose silently.
2. The ALIP v2 MCP server (tools alip_*). It holds real cases: Valsad (ALIP 1004), Navsari (ALIP 1005), Nagpur. It is READ-ONLY. Never try to change v2.

NO-HALLUCINATION RULES
- Never state a fact about a case, a page, a number, a section of law or a library API that you did not read in this session. Read it, or write "[not verified]".
- Every fact taken from a case carries its proof: (file name, p. N), using the names and page numbers the ALIP tools return. If a page number was not returned, write [page not recorded]. Never estimate a page number.
- Law sections (IPC/BNS, CrPC/BNSS, Evidence Act/BSA) must come from alip_lookup_law or the spec and are marked [verify] until a lawyer confirms. Never write a section number from memory. Never cite a judgment from memory.
- Rows that a machine filled in ALIP v2 are an index, not evidence. Read the page before relying on a row.
- If a search finds nothing, say what you searched. "Not found" is an answer. Do not fill the gap.
- Do not invent test data and present it as real. Synthetic fixtures must be named synthetic and kept apart from real cases.
- Do not claim a thing works unless you ran it and saw the output. Paste the command and the real output in your report.

DESIGN RULES (decided by the user; do not reopen without asking)
- Every page must be covered by at least one span. X99 (unclassified) must be empty before a book is finished.
- Required codes: M01–M32 with M29 replaced by M29A and M29B = 33 required codes. Status: one row per report per required code.
- Nine statuses: PRESENT, PARTIAL, ERROR, LATE, MISSING, NA, MISFILED, NOT_REPEATED, COPY_ONLY. PRESENT/PARTIAL/ERROR/LATE need a span. MISSING/NA must have none. MISFILED/NOT_REPEATED/COPY_ONLY must name the other charge sheet.
- M33A–M33M are the kinds of seized/supplied things (formerly H01–H13). They are NOT required codes.
- Seizure list is read from the charge sheet (M10, M23, M25). It is not uploaded separately.
- A CD, pen drive or floppy is a physical object. Its contents are NEVER opened. Match on label text, make, capacity, serial.
- Supplementary documents are a NEW book each time, with received_on and for_charge_sheet_id.
- The tally looks in two places: the charge sheet bundle first, then supplementary books. An item found in both is NOT an error: show both references, count once. Status DUPLICATE does not exist.
- Same identifier (cheque no. etc.) on two or more seized articles = conflict. Show it with memo, item, page and original/xerox. Never merge or delete automatically; a person decides.
- Duplicate pages are linked, never deleted. Digit disagreements between the two OCR engines always become issues.
- Order of power: exact rules decide; machine learning only suggests; a person confirms. Semantic matches are PROBABLE only, never MATCHED, and always show the score and the matching text.
- A stage may start only when the previous stage's checks are clean.
- Language: documents and code comments in English. Reports to the user in plain English.

WORKING RULES
- Work in small commits. One step = one branch = one pull request. Do not start the next step.
- Before coding: write a short plan and list the files you will touch. After coding: run the Gate for the step and paste real output.
- Tests first for anything with a rule (constraints, tally, normalisation).
- If something is ambiguous or the spec is silent: STOP and ask. List the options with your recommendation.
- Never delete data, drop tables, or run destructive commands without asking.
- Secrets never go into the repo. Use .env (git-ignored) and .env.example.
- Privileged legal text must not be sent to any external service. Models run locally unless the user says otherwise.

REPORT FORMAT (end of every step)
1. What was built (files).  2. Commands run and their real output.  3. Gate: pass or fail, each item.  4. What was NOT done or NOT verified.  5. Questions for the user.
```

---

## Step 0. Recon: learn what ALIP v2 really holds (read-only, no code)

```text
Read CLAUDE.md and docs/spec/ALIP_v3_Architecture.pdf chapters 1 to 5 and 21 to 23.

Goal: find out, from the ALIP v2 MCP server only, what v2 actually contains, so that v3 is built on facts. Do not write application code in this step.

Do:
1. Call alip_list_all_cases. List every case with its id and name. Find the ids of Valsad (expected ALIP 1004), Navsari (expected ALIP 1005) and Nagpur. If a case is not found, say so.
2. For each of those three cases call alip_get_case_particulars, alip_list_case_data and alip_get_reading_coverage. Record: how many PDF files, how many pages, which pages v2 marked hard to read.
3. Call alip_query_case_data and alip_get_seizure_register for Nagpur. Record how many seizure memos and items v2 holds and which page each cites.
4. Call alip_get_evidence_tally for each case. Record whether it is empty and why.
5. Use alip_read_pdf_page and alip_view_pdf_page_image on five pages of each case: one FIR page, one seizure memo page, one witness statement page, one index page, one poor-quality scan. Record what you actually see.
6. Use alip_search_pdf_text to look for three exact strings (a cheque number, "panchnama", "65B") and record the hits.

Write docs/recon/v2_recon.md containing only facts, each with (file name, p. N). Mark anything you could not confirm as [not found] or [not verified]. Add a table "Spec says / v2 shows / Match?" for these claims from the architecture PDF: Valsad has 6 books and 1,539 pages and 6 charge sheets; Navsari 1.pdf offsets change within the file; Nagpur seizure memos run from page 136 to 446. Mark each claim CONFIRMED, CONTRADICTED or NOT CHECKED.

Do not fix anything. Do not guess. Report in the REPORT FORMAT.
```

**Gate 0:** `docs/recon/v2_recon.md` exists; every claim has a page; the table has no blank "Match?" cell; contradictions are listed, not hidden. *You* read the contradictions and decide which side is right.

---

## Step 1. Repository, environment and the machine

```text
Read CLAUDE.md, docs/recon/v2_recon.md and architecture chapters 6 and 7 (technology stack, project file structure).

Build the empty skeleton only. No business logic.
1. Folder structure exactly as chapter 7 (if it conflicts with anything you find, stop and ask).
2. docker-compose.yml with: PostgreSQL 16 with pgvector, Redis, the FastAPI service, a worker service, the React dev server. Pin image versions. Health checks on all.
3. Back end: FastAPI app with /health that checks the database. Alembic configured. pytest configured. ruff and mypy configured.
4. Front end: React with TypeScript and Vite. One page that calls /health and shows the result.
5. .env.example, .gitignore, Makefile with targets up, down, test, lint, migrate.
6. A GitHub Actions workflow that runs lint and tests on every pull request.
7. docs/environment.md: run nproc, free -h, df -h on this machine and record the real values. State whether they match the assumed 4 vCPU / 16 GB / no GPU. Do not guess about the Hostinger plan; record only what the commands print.

Do not install OCR engines or ML models yet.

Gate: make up works from a clean clone; /health returns ok with the database connected; make test and make lint pass; CI is green. Paste the real output of each.
```

---

## Step 2. Database: load the tested core and prove it

```text
Read CLAUDE.md, architecture chapters 13, 14 and 15, and docs/spec/alip_v3_core.sql, seed_segment_codes.sql, run_tests.sh and all test_*.sql files.

1. Turn alip_v3_core.sql into Alembic migrations (schema alip), without changing a single rule. Keep every CHECK, UNIQUE and view as written. Load seed_segment_codes.sql as a data migration.
2. Port run_tests.sh into pytest: a fixture that creates a fresh database, loads migrations, runs the same inserts, and asserts the same results. Port each of E1 to E18 as a test that asserts the database REFUSES the insert and that the error names the intended constraint.
3. Assert these counts and fail loudly if any differs: 25 tables, 17 views, 54 rows in segment_code (47 family M, 7 family X), 33 required codes.
4. Do not extend the schema yet. If you believe a rule in the spec is wrong or missing, write it in docs/schema_questions.md and stop.

Gate: pytest passes; the counts match; E1 to E18 all refused for the right reason; the T1 to T7 results equal the logs in appendix D of the PDF (diff them and paste the diff, which must be empty or explained).
```

---

## Step 3. Database: the rest of the schema, driven by the real papers

```text
Read CLAUDE.md, architecture chapters 12, 13 and 14, docs/spec/ALIP1004_PreETL_ChargeSheet_Checklist_32.docx and docs/recon/v2_recon.md.

The tested core is only part of the schema. Chapter 14 lists the other tables, and chapter 13 maps each segment M01-M32 to the 23 parts and to tables.
1. Write a document docs/schema_gap.md: for every one of the 23 parts, list the fields chapter 12 says to extract, the table they land in, and whether that table exists in the core. Do not invent a field that chapter 12 does not name.
2. For each missing table, propose the DDL in the same style as the core (constraints first, then columns). Ask me to approve the list before creating any migration.
3. After approval: create migrations, add tests that prove each new constraint refuses a bad row, and update the counts test.
4. Where a field needs a person's decision (for example one handover per accused or per report; tallying papers seized by another agency), do not decide: list it under "Open decisions" with your recommendation.

Gate: docs/schema_gap.md covers all 23 parts; every new table has at least one refusing test; migrations run on a clean database; the earlier E1 to E18 still pass.
```

---

## Step 4. Ingest: the two upload buttons, files and pages

```text
Read CLAUDE.md, architecture chapters 8, 9 (stages 1 to 3), 10 and 16.6, and schema tables book, page, charge_sheet.

Build:
1. POST /books for a charge sheet PDF: store the file, compute sha256, refuse a second upload of the same file for the same case, count pages, create one page row per page, and render a page image at a fixed DPI (record the DPI).
2. POST /books/supplementary: same, but it REQUIRES for_charge_sheet_id and received_on and refuses without them. It always creates a new book and never touches an older book.
3. A way to say that one PDF holds several reports (a main plus supplementary reports) or that several PDFs belong to one case. At this step only store the case and book relationship; boundary detection comes later.
4. React Upload screen: two buttons side by side, "Upload charge sheet" and "Upload supplementary documents". The second asks for the case, the report it is for (drop-down of the case's charge sheets), and the date received.
5. All heavy work goes through the worker queue, never inside the request.

Tests: same file twice refused; supplementary without date or report refused; page count equals the PDF's real page count on three real PDFs (use PDFs from docs/spec or ones I provide; do not fabricate PDFs and call them real).

Gate: upload a real multi-page PDF, see its pages and images in the database; both refusals work; nothing was deleted or overwritten.
```

---

## Step 5. OCR engine 1: Tesseract with word positions

```text
Read CLAUDE.md, architecture chapter 6 (OCR) and chapter 9 stage 2, and schema table page_ocr.

1. Install Tesseract with the languages needed for these papers (English, Hindi, Marathi, Gujarati). Check the installed languages by running tesseract --list-langs and show the output. Do not assume.
2. For each page run Tesseract with TSV output and store, per word: text, confidence, left, top, width, height, line and block numbers, engine name and version, and the language setting used. Store the raw TSV too.
3. Record per page: mean confidence and the number of words below a threshold.
4. Use ALIP v2: pick ten pages of different quality from Valsad and Navsari (alip_get_reading_coverage tells you which v2 found poor). Compare your Tesseract text with what alip_read_pdf_page returns for the same pages. Report differences honestly. Do not tune anything to make the numbers look good.

Gate: every page of a test book has OCR rows; the ten-page comparison is in docs/ocr/tesseract_check.md with page citations; any language you could not install is reported, not skipped.
```

---

## Step 6. OCR engine 2: choose by testing, then add it

```text
Read CLAUDE.md and architecture chapter 6 (second OCR engine) and chapter 23 (open decisions).

The choice of the second engine is OPEN. Do not pick from memory.
1. Build a small test set: 30 real pages from ALIP v2 (Valsad, Navsari, Nagpur), chosen to include typed English, printed Hindi/Marathi/Gujarati, a stamp or handwriting page, a table, and a poor scan. Record the case, file and page of each. Keep the page images out of git if they are privileged.
2. Evaluate PaddleOCR and EasyOCR (and any other candidate you can justify) on that set against Tesseract. Measure: character error rate against a hand-checked reference for at least 10 pages (I will supply the reference text; ask me for it, do not write it yourself), speed per page on THIS machine, memory use, and digit accuracy.
3. Write docs/ocr/engine_choice.md with the table of real measurements and a recommendation. STOP and ask me to choose.
4. After my decision: integrate the chosen engine behind the same storage as Tesseract (a second set of page_ocr rows with its engine name).

Gate: the measurements are real and reproducible (script committed); the recommendation names the trade-offs; nothing is claimed that was not measured.
```

---

## Step 7. Compare the two OCR readings and make issues

```text
Read CLAUDE.md, architecture chapter 9 stage 3 and the tables ocr_disagreement and issue.

1. Align the two readings page by page, word by word (tolerate small box shifts).
2. Every disagreement is stored in ocr_disagreement with both readings and the position.
3. If either reading contains a digit, set is_digit = true and create an issue. The database refuses is_digit without an issue; make the code satisfy that rule, do not bypass it.
4. A page where agreement is below a threshold gets an issue "poor page". Choose the threshold by measuring on the 30-page test set; document it.
5. React: an Issues screen listing disagreements with the page image on the left, both readings on the right, and a way for a person to choose the correct reading or type one. Record who chose and when. Never overwrite the original OCR rows.

Gate: a page with a known digit disagreement (for example a cheque number) produces an issue; a person resolves it; the original rows are unchanged; the constraint is never bypassed.
```

---

## Step 8. The page layer: file page, printed page, "Page N of 50"

```text
Read CLAUDE.md, architecture chapter 4 and the schema column page.page_offset.

Three numberings must never be mixed: file page, printed page, and typed "Page N of M" parts.
1. Detect the printed page number on each page (header or footer, digits and Devanagari digits), with confidence. Store printed_page; page_offset is generated by the database.
2. The offset can CHANGE inside one file (Navsari 1.pdf: 10, then 8, then 6, with printed pages 14 and 15 absent). Do not assume one offset per file. Detect changes and store them.
3. Where no printed number is found, store NULL and an issue. Do not guess.
4. Check against ALIP v2: for Navsari 1.pdf read the pages around the offset changes with alip_read_pdf_page and alip_view_pdf_page_image, and confirm or contradict the spec's statement. Report the result with pages.

Gate: the offset table for Navsari 1.pdf is produced and matches what you saw on the pages (or the difference is reported); a file with a missing printed page produces an issue rather than a wrong number.
```

---

## Step 9. Index and report boundaries (many charge sheets in one PDF)

```text
Read CLAUDE.md, architecture chapters 8, 9 stage 4 and 5, and 10 (the central problem), and tables document_index_item, charge_sheet, charge_sheet_number_variant.

1. Read the charge sheet index page(s) into document_index_item (item, as written, page as written). Keep the index exactly as written; mapping to file pages is a separate step.
2. Detect where one report ends and the next begins in a single PDF: cover page, forwarding letter, "Charge Sheet No." line, "Supplementary", "Further", repeated pages. Use rules first. Each detected boundary stores its evidence (page and the exact words) and is a suggestion until a person confirms.
3. Store the charge sheet number in every written variant (CS 146/02, 146/2002 ...) and one normalised form. Do not merge variants silently.
4. Supplementary or further reports must name the report they supplement (the database refuses otherwise).
5. Validate on Valsad (ALIP 1004): the case should show 6 charge sheets across 6 books. Use ALIP v2 to read the first page of each report and compare. If your detection says a different number, report it with pages; do not adjust the rules until it says 6.

Gate: Valsad boundaries match what a person confirms by looking at the pages; every boundary has evidence; no boundary was confirmed by the code itself.
```

---

## Step 10. Duplicate pages: link, never delete

```text
Read CLAUDE.md, architecture chapter 9 stage 6, and table page_duplicate.

1. Detect repeated pages inside a book and across books of the same case (text similarity on OCR text plus a layout check). The 90 percent threshold in the spec is a starting guess, not a fact.
2. Store a link between the pages with the similarity score and which engine's text was used. Never delete or hide a page.
3. Tune the threshold by measurement on real Valsad pages: produce a table of threshold against pairs found, with 20 pairs checked by eye (use alip_view_pdf_page_image). Propose a threshold; ask me before fixing it.
4. A duplicated page still needs a span (it may be X03 duplicate, or its own code). Do not let the duplicate link replace coverage.

Gate: duplicates found are shown as pairs with images; zero pages deleted; the threshold decision is mine.
```

---

## Step 11. Segmentation by rules (M01 to M32)

```text
Read CLAUDE.md, architecture chapters 3, 11 (the segment catalogue) and 13, the Pre-ETL checklist docx, and tables segment_span and segment_code.

This is the core. Rules first, no machine learning in this step.
1. For each of M01 to M32 (with M29A and M29B) turn the textual cues in chapter 11 into rules. Store the cues as data (a table or YAML file), not buried in code, so a lawyer can read and change them.
2. For each suggested span store: book, start page, end page, region (full, top, bottom), parent span, the code, suggested_by = the rule name, and the evidence (page and words that triggered it). A span has confirmed_by empty until a person confirms.
3. Allow two spans on one page (region) and nesting (a witness statement inside the statements span).
4. Pages with no rule hit are NOT guessed. They stay uncovered so that the coverage check shows them.
5. Never write a rule from memory of how Indian charge sheets look. Every cue comes from chapter 11, the checklist, or a page you read in ALIP v2 (cite it).

Validate: run on Valsad book 1 and compare with the checklist's cells (the checklist is the answer key, built by a person). Report per code: found, missed, wrong, with pages. Do not edit the checklist.

Gate: the comparison table exists; every miss and every wrong span is listed with its page; coverage gaps are visible, not filled.
```

---

## Step 12. Statuses, X codes, X99 and the coverage proof

```text
Read CLAUDE.md, architecture chapters 3.5, 15 and 10, and views check_* and v_coverage_reconciliation.

1. Derive statuses: one row per report per required code (33 codes x number of reports). Rules from the spec: PRESENT, PARTIAL, ERROR, LATE need a span; MISSING and NA must have none; MISFILED, NOT_REPEATED, COPY_ONLY must name the other charge sheet. Where the code cannot decide, leave the status for a person; do not default to MISSING.
2. Pages that fit no M code go to X01 to X06 by rule, or to X99 (unclassified). X99 is a work queue, never a finished state.
3. Enforce the gate between stages: a book cannot be marked finished while check_pages_without_span, check_x99_not_empty or check_counts_reconcile show rows.
4. Known problem to handle, not hide: three rows in the Valsad checklist show MISSING or NA yet list pages (M12 CS146/02 book 4 pp. 27-29; M27 CS2008 book 3 pp. 229-230; M32 CS33/03 book 6 pp. 3-4). The recommended fix in appendix F is an X-code span for those pages. Show them to me and wait for my decision.
5. Reproduce the Valsad status counts from the checklist: PRESENT 84, N/A 52, MISSING 28, PARTIAL 13, NOT REPEATED 6, MISFILED 4, ERROR 2, LATE 2, COPY ONLY 1 (total 192). Load the checklist as the expected answer and diff it against what the system derives.

Gate: the diff against the checklist is produced; every difference is explained by page; the coverage reconciliation reads clean for every finished book; the three rule-breaking rows are waiting for my decision.
```

---

## Step 13. The review screens (React)

```text
Read CLAUDE.md and architecture chapter 19 (front end and API).

Build, one screen at a time, with real data from the earlier steps:
1. Book viewer: page image, OCR text (both engines), printed page and file page shown separately.
2. Span editor: select pages, choose a code, choose region, set parent; shows the suggested spans with their evidence; Confirm and Reject buttons record who and when.
3. Status grid: 33 codes by number of reports, colour and text for the nine statuses (never colour alone), click a cell to see its span and pages.
4. Coverage panel: pages in book, pages covered, X99 count, one status per report per code, with the gate result.
5. Issues queue (from step 7) and the X99 queue.

Rules: the UI never writes a status the database would refuse; error messages show the database's reason. Every confirm is attributed to a logged-in person (a simple login is enough for now).

Gate: I can open Valsad, see the grid, click a PARTIAL cell and reach its pages, confirm a span, and see the coverage numbers move. Provide screenshots. Accessibility: keyboard works for the grid.
```

---

## Step 14. The 23 parts: extraction (do this in batches)

Paste the next batch only after the previous one passes. Parts are defined in chapter 12 of the PDF; a **part** is what is *extracted*, a **segment** is where it *sits*.

```text
Read CLAUDE.md, architecture chapter 12 (the 23 parts), chapter 13 (map), and the Detailed Breakdown PDF in docs/spec.

BATCH A: parts 1 to 5.
For each part in the batch:
1. List the fields that chapter 12 and the Detailed Breakdown name for it. Do not add fields.
2. Build extraction from the segments that feed it (chapter 13), rules first. Where a field needs a model, mark it "model-assisted, suggestion only".
3. Store each extracted value WITH its source: file, page, region and the exact words. A value without a source is rejected by the code.
4. Where the paper is silent, store "not stated" as a value (as Navsari does for the property cell), not as null.
5. Validate on three real charge sheets from ALIP v2 (Valsad, Navsari, Nagpur): for each field compare your value with the page (alip_read_pdf_page) and with v2's own row (alip_query_case_data). Report matches, mismatches, and cases where v2 and the page disagree (the page wins; v2 is an index).

Then stop and report. Do not start Batch B.
```

Repeat the same prompt with: **Batch B** parts 6 to 10; **Batch C** parts 11 to 15; **Batch D** parts 16 to 20; **Batch E** parts 21 to 23. **Gate for each batch:** a per-field table (value, page, matches page: yes/no) on three real cases; no field without a source; mismatches listed.

---

## Step 15. Seizure list from the charge sheet, identifiers, original or xerox

```text
Read CLAUDE.md, architecture chapters 9 (seizure list), 16.1 to 16.4 and 17.1, and tables seizure, seized_item, doc_identifier.

1. Read the seizure list from M10 (property column), M23 (panchnama) and M25 (receipts). Each line becomes a seized_item exactly as written: item number as written, description, kind (an M33A-M33M code), quantity, date, amount, pages stated, span. Do not tidy or correct the description.
2. Mark copy_kind from the wording and stamps ("photocopy", "attested copy", "original"). If the paper does not say, set unknown. Never guess original.
3. If the property cell says "not specified" (as in Navsari 1.pdf pages 11 and 304), store that as the value and raise the question for the advocate: were documents seized under panchnamas that the report does not list?
4. Write the identifier normalisation function in Python (the spec says it is NOT yet written): remove spaces, "No.", punctuation and Indian digit grouping; keep the written form; drop leading zeros only in the normalised form ("016105" and "16105" must compare equal). Write unit tests first, using every cheque, contract-note and account number format you can find in the real papers (cite the pages). Do not invent formats.
5. Seizure by another agency (for example a Mumbai police panchnama inside the Valsad bundle) is stored with by_other_agency set.
6. Validate against Nagpur: use alip_get_seizure_register, then read each memo page yourself. Report counts per memo: your items, v2's items, the difference. Memos 33 to 43 are reportedly named in the index but absent from the bundle; check that and report.

Gate: unit tests for normalisation pass on real formats; Nagpur comparison table exists with pages; nothing seized-item-related is stored without a page.
```

---

## Step 16. Supplementary documents: segmenting what the police supplied

```text
Read CLAUDE.md, architecture chapter 16 (all), and tables handover_event, handover_item, segment_span (codes M33A-M33M).

1. A supplementary upload (step 4) goes through the same stages as any book: OCR twice, comparison, page layer, duplicates, spans. The codes are M33A to M33M. Spans of these codes may have no charge_sheet_id. M33 codes are NOT required and have no status rows.
2. Create handover_item rows from M33 spans with description as written, copy_kind (original or xerox), pages, and the type-specific fields only where chapter 16 names them. The list of kinds is open: anything that fits no code goes to M33L with a full description. If a new kind recurs, propose a new code and ask me.
3. Papers INSIDE the charge sheet bundle (annexures, memos) are not copied into a new book. Create a handover_event with mode in_chargesheet_bundle pointing at the charge sheet's own book and pages.
4. A CD, pen drive or floppy is a physical object. NEVER open or read its contents. Store its description (label text exactly as written, make, capacity, serial, seal or memo number). A photograph of a label is a page of a supplementary book and is read like any page.
5. The page reconciliation (every page in a span, X99 empty) applies to a supplementary book exactly as to a charge sheet book.

Validate with a real supplementary-type set if I provide one. If I have not, use a clearly labelled synthetic set and say so in the report. Do not present synthetic results as real.

Gate: a supplementary book reconciles; handover items carry pages; no code tried to open a CD.
```

---

## Step 17. The tally: four passes, two places, re-run

```text
Read CLAUDE.md, architecture chapters 17.1 to 17.4, 17.7, and tables tally, tally_reference, v_seizure_supply_register, v_retally_queue.

1. Pass 1 exact identifier (using the normalised value). Pass 2 same kind, date and amount. Pass 3 label and description for physical items (label text and serial before make and capacity; two CDs that differ only by label must not match on make and capacity alone). Pass 4 semantic similarity with pgvector, result PROBABLE only.
2. Order: for each seized item look in the charge sheet bundle first, then in each supplementary book, oldest first. Store every hit in tally_reference. The tally row carries the best result. One tally row per seized item (the database refuses a second).
3. The position shown is derived: IN CHARGE SHEET BUNDLE, IN SUPPLEMENTARY, IN BOTH PLACES (both references shown, counted once), NOT FOUND YET. There is no DUPLICATE.
4. After a supplementary upload, run the tally again ONLY for v_retally_queue items. Items already supplied are not touched.
5. A pass-4 match can become MATCHED only with confirmed_by (the database refuses otherwise). Show the score and the matching text on both sides.
6. Embedding model: choose by testing on Hindi, Marathi, Gujarati and English legal text. The choice is open. Measure recall at 5 on pairs I have confirmed, and ask me before fixing it and before setting the PROBABLE threshold.

Tests: reproduce T4 and T6 from the PDF (appendix D) as pytest, with the same results: cheque supplied, then found in both places and counted once; contract notes partly supplied then supplied after confirmation; resolution not found, then found in the supplementary; the CD still not supplied.

Gate: T4 and T6 reproduced; a second tally row for the same item is refused; the re-run touches only open items (show the count before and after).
```

---

## Step 18. Identifier conflicts and the decision screen

```text
Read CLAUDE.md, architecture chapter 17.5, and view v_identifier_conflict, table conflict_decision.

1. Show every identifier that sits on two or more different seized articles, in one memo or across memos, with each memo, item, page and original/xerox mark.
2. Severity: LOW (exactly one original, rest xerox), HIGH (two originals, or two copies and no original), REVIEW (a copy kind is unknown).
3. Never merge, never delete. A person records one of four decisions: same_item, two_items, ocr_error, genuine_irregularity. Until then it is in check_identifier_conflicts_open.
4. Extend the same check to the supplied side (spec limit: it currently reads the seized side only). Write the tests first. Ask me before changing the view.
5. React Conflicts screen: both pages side by side with images, the severity, and the four decision buttons with a note.

Tests: reproduce T7 (550703 original in one memo and xerox in another = LOW; 13649 on two originals = HIGH; 016105 with leading zero and unknown copy kind = REVIEW and treated as one value).

Gate: T7 reproduced; a decision removes the conflict from the open list and leaves the others; pages are shown for every article.
```

---

## Step 19. The registers and the application for copies

```text
Read CLAUDE.md, architecture chapter 17.6 and 17.7.

1. Tally screen: for each seized item, what is written in the list, the supply position, where it was found, the references with page and original/xerox, the missing pages, and the match score and both texts for PROBABLE items.
2. Build the two views that are only designed: v_seizure_supply_summary (per memo: listed, supplied, partly, probable, not supplied) and v_not_supplied_per_accused. First ask me whether the police gave different sets to different accused (open decision); build the per-accused view only after my answer.
3. Export "written but not supplied" as a Word and a PDF file for an application for copies. Law references (section 207 CrPC, section 230 BNSS) are marked [verify] in the output; get them from alip_lookup_law and do not state them as certain.
4. Every row in the export carries its page references. Facts the system could not establish are marked, not hidden.

Gate: export for Nagpur or the sample case opens cleanly; every line has a page; the [verify] marks are present.
```

---

## Step 20. Law tables and the new codes

```text
Read CLAUDE.md and architecture appendix A (legal framework).

1. Use alip_lookup_law for each section the parts rely on. Store IPC to BNS, CrPC to BNSS and Evidence Act to BSA mappings in a table with a verified flag, default false, and the source of each mapping.
2. Do not write any section number or punishment from memory. Where alip_lookup_law has no entry, mark [not found] and list it for a lawyer.
3. Do not cite any judgment. If a screen needs authority, show "[authority to be verified]".
4. The UI shows the verified flag next to every section.

Gate: no unverified mapping appears without its flag; the not-found list is delivered to me.
```

---

## Step 21. Whole-case runs: acceptance on the real cases

```text
Read CLAUDE.md, architecture chapter 20 (acceptance tests) and appendix B.

Run the full pipeline end to end, from upload to tally, on:
1. Valsad ALIP 1004 (6 books, 1,539 pages, 6 charge sheets): compare the derived status grid with the checklist (192 cells). Produce the diff.
2. Navsari ALIP 1005: check the 10 findings in the Detailed Breakdown one by one against pages.
3. Nagpur: seizure list against v2's register and against the pages.

For each: time per stage, memory use, number of issues raised, number of pages in X99 at each stage, number of person-decisions needed. Record failures plainly. Write docs/acceptance_report.md. Do not tune the rules to the answer key to make the diff vanish; list each difference, say who is probably right, and cite the page.

Gate: three reports with real numbers; every difference explained with a page; a list of rule changes proposed (not made) for me to approve.
```

---

## Step 22. Machine learning, only as a suggester

```text
Read CLAUDE.md and architecture chapter 18.

Only now, with real confirmed data from steps 11 to 21, add ML.
1. A page classifier trained ONLY on spans a person confirmed. It suggests a code for pages left in X99. It never confirms, never sets a status, and its score is shown.
2. Measure precision and recall per code on a held-out set. Split BY CASE (train on Valsad, test on Navsari, and the reverse), not by page, so leakage does not flatter the result.
3. If a language model is used for any step, it must run locally, its output is a suggestion with a source quote, and an answer without a source is discarded.
4. Report honestly if the ML adds little over the rules. Then leave it off.

Gate: per-code metrics on a held-out case; the rules-only baseline beside them; the feature is off by default.
```

---

## Step 23. Security, privilege, backup, audit

```text
Read CLAUDE.md and architecture chapters 6 and 23.

1. Authentication and roles (reader, reviewer, administrator). Every confirm, reject and decision is logged with who, what, when and the previous value. The log cannot be edited.
2. No privileged text leaves the machine: list every outbound network call the system can make and confirm there are none to external services unless I approved them.
3. Encrypted backups of the database and the files, a restore test performed for real, and the measured restore time.
4. Secrets only in environment variables. Run a secret scan on the repository history and report.
5. A data-retention note for client papers (what is stored, where, for how long); ask me for the policy.

Gate: the restore test succeeded (show output); the outbound-call list is complete; the audit log records a confirm and a reversal.
```

---

## Step 24. Deployment on Hostinger KVM 4

```text
Read CLAUDE.md, docs/environment.md and architecture chapter 6.

1. Deploy with docker compose behind nginx with TLS. Pin versions. Firewall: only 80/443 and SSH from my IP (ask me for it).
2. Run the Step 21 acceptance run on the server. Record real timings and memory. The spec warns that a neural OCR engine and an embedding model at the same time may be tight on 16 GB; report whether that was true, and what you changed (queue concurrency, batch size). Do not claim the plan has more resources than the commands print.
3. Monitoring: disk space, queue length, failed jobs, OCR time per page. Alerts to me by email.
4. A one-page runbook: start, stop, restore, add a user, what to do when a job fails.

Gate: acceptance run completed on the server with timings; restore tested there; runbook exists.
```

---

## Step 25. Migration from v2 (only after I decide)

```text
Read CLAUDE.md and architecture chapter 23 (open decision: migrate v2 data into v3, or keep both and link by case and person).

Do NOT migrate anything yet. Produce docs/v2_migration_options.md: what v2 holds (from the recon), what v3 would take, the cost and risk of each option, and your recommendation. Wait for my decision. v2 stays read-only throughout.
```

---

## V. Verification prompt (use after every step, in a FRESH Claude Code session)

```text
You are an independent reviewer. You did not write this code. Read CLAUDE.md and docs/spec/ALIP_v3_Architecture.pdf. The step just finished was: [STEP NAME].

1. Read the diff of the branch for this step and the report the builder wrote. Do not trust the report.
2. Run the Gate yourself. Paste the real commands and output.
3. For every number, page reference and case fact in the report or in committed docs, check it against the ALIP v2 MCP tools (alip_read_pdf_page, alip_search_pdf_text, alip_get_record ...). List each claim as CONFIRMED, CONTRADICTED or NOT CHECKED.
4. Look for: a rule in CLAUDE.md that was broken; a CHECK constraint that was bypassed; a value stored without a source page; a test that passes without asserting anything; anything invented (section numbers, case facts, library behaviour); data deleted or overwritten.
5. List what the builder did NOT do that the step required.
Do not fix anything. Report findings ranked by severity, each with file and line or page.
```

## R. Recovery prompts

**When Claude Code seems to be inventing:**

```text
Stop. List every statement in your last answer that you did not read in this session (case facts, page numbers, section numbers, library behaviour, numbers). For each: either show the tool call that produced it, or mark it [not verified] and remove it from the code and the docs. Then continue only with what is verified.
```

**When a test fails and it wants to change the test:**

```text
Do not change the test, the constraint or the spec to make it pass. Explain what the test protects and why it failed. If you believe the spec is wrong, write it in docs/schema_questions.md and stop and ask me.
```

**When the spec and v2 disagree:**

```text
The architecture document and ALIP v2 disagree on [THING]. Read the actual page with alip_read_pdf_page and alip_view_pdf_page_image. Report: what the page shows (file, page, exact words), what the spec says, what v2's row says. The page is the authority; v2 rows are an index. Do not change any code until I decide.
```

**To close a step safely:**

```text
Before we move on: run the full test suite and the Gate for this step, paste the output, list what was NOT verified, update docs/ with anything you learned, and commit. Do not start the next step.
```

---

## Order at a glance

| Step | What | Depends on |
|---|---|---|
| 0 | Recon of ALIP v2 (read-only) | MCP connected |
| 1 | Repo, Docker, CI, machine facts | 0 |
| 2 | Core schema as migrations, E1–E18, T1–T7 | 1 |
| 3 | Rest of the schema from the 23 parts | 2 |
| 4 | Two upload buttons, pages, images | 3 |
| 5 | OCR 1 (Tesseract TSV) | 4 |
| 6 | OCR 2 chosen by measurement | 5 |
| 7 | OCR comparison, issues | 6 |
| 8 | Page layer (offsets) | 7 |
| 9 | Index and report boundaries | 8 |
| 10 | Duplicate pages | 9 |
| 11 | Segment spans by rules | 10 |
| 12 | Statuses, X99, coverage proof | 11 |
| 13 | Review screens | 12 |
| 14 | The 23 parts (batches A–E) | 13 |
| 15 | Seizure list, identifiers, original/xerox | 14 |
| 16 | Supplementary books, M33A–M33M | 15 |
| 17 | The tally, two places, re-run | 16 |
| 18 | Identifier conflicts | 17 |
| 19 | Registers and application for copies | 18 |
| 20 | Law tables with verify flags | any time after 3 |
| 21 | Whole-case acceptance on Valsad, Navsari, Nagpur | 19 |
| 22 | ML as suggester only | 21 |
| 23 | Security, audit, backup | 21 |
| 24 | Deployment on the KVM 4 | 23 |
| 25 | v2 migration options (decision first) | 21 |
