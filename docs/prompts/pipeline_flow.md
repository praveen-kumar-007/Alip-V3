# How a file goes through ALIP v3, from upload to finished

This page follows one uploaded PDF (a "book") from the moment it is uploaded until it can be marked finished. Every statement below was read in the code on 6 December 2026. Where the code does not say something, the text says **[not verified]**.

Words used on this page:

- **book**: one uploaded PDF. It is either a **charge sheet book** (`kind = 'chargesheet'`) or a **supplementary book** (`kind = 'supplementary'`, the "additional documents" later handed over by the police; segment code M33).
- **span**: a run of pages given one segment code (M01 ... M33, X01 ... X99).
- **stage**: one step of the processing, for example `ocr` or `tally`.
- **job**: one row of the database table `job`; a background worker runs it.
- **rules only**: the stage uses fixed patterns and word lists in our own code. Nothing is sent outside the server.
- **model**: the stage sends page text (or a page image) to the Claude API (Anthropic). The exact prompts are in `llm_prompts.md`.

---

## 1. Upload

Source: `backend/app/api/routes_cases.py` (routes `POST /cases/{case_id}/books` and `POST /cases/{case_id}/books/supplementary`), `backend/app/services/books.py` (`create_book`).

What happens inside the upload request, and nothing more (the slow work is left to the worker):

1. The file is stored untouched and its SHA-256 is recorded.
2. The same file (same SHA-256) uploaded twice for one case is refused.
3. A supplementary upload must carry the date it was received (`received_on`, not in the future) and the report it is for (`for_charge_sheet_id`, a report of the same case). Otherwise it is refused.
4. One `page` row is made for every page of the PDF.
5. A job is queued: `kind = 'pipeline'`, `payload = {"phase": 1}`.
6. The upload is written to the audit log (`book.upload`).

---

## 2. The queue and the worker

Source: `backend/app/pipeline/runner.py` (`enqueue`, `claim`, `run_job`, `_run_pipeline`), `backend/app/worker.py`, `backend/app/config.py`, `backend/app/db/sql/0003_platform.sql` (tables `job`, `job_event`).

- The worker is started with `python -m app.worker`. It takes **one job at a time** (the docstring of `worker.py` gives the reason: the server has about 4 vCPU and no GPU, marked "unverified" there).
- **Claiming a job.** The worker takes the oldest job whose status is `queued` and whose `not_before` time has come, using PostgreSQL `FOR UPDATE SKIP LOCKED`, so two workers never take the same job. The job becomes `running`, gets the worker's name and `attempts` goes up by one.
- **Heartbeat.** While a job runs, a small thread writes `heartbeat_at` every 30 seconds.
- **A dead worker.** At every claim, a `running` job whose heartbeat is older than `ALIP_WORKER_STALE_MINUTES` (default 10) goes back to `queued`, or to `failed` once `attempts` has reached `max_attempts` (default 3 in the table).
- **Polling.** With nothing to do the worker waits `ALIP_WORKER_POLL_SECONDS` (default 2.0 s) and asks again.
- **Stopping.** On SIGTERM or Ctrl-C the worker finishes the job it is running, then stops.
- **A failed job.** The error is written as a `job_event` with level `failed`. If attempts are left, the job is queued again after 30 s × attempts; if not, the job is `failed` and the book's state becomes `failed`.
- **Each stage** runs in its own database transaction and writes a `job_event` (`started`, then `ok` / `warn`, with its numbers and the seconds it took).
- **Progress.** While a stage is running, its count (pages, spans, memos ...) is written to `job.progress` in a separate short transaction at most once every two seconds (`backend/app/pipeline/progress.py`). It is for display only. The Processing screen's labels and time-weights for each stage are in `backend/app/services/processing.py`.

Job kinds the runner knows (`_run_job`):

| kind | what it runs |
|---|---|
| `pipeline` | the stages of phase 1 or phase 2 of one book (below), or only the stages named in `payload.stages` |
| `retally` | stage `tally` for the whole case (queued by `POST /cases/{case_id}/retally` and by `services/purge.py`) |
| `reindex` | stage `chunks` (the search index) for one book. No code in `backend/app` was found that queues it **[not verified who queues it]** |

The table also allows the kind `export`, but the runner raises "unknown job kind" for it.

---

## 3. The two phases

Source: `backend/app/pipeline/runner.py`, `PHASES` and `_run_pipeline`.

- **Phase 1** is queued by the upload.
- When phase 1 ends (and the job did not name its own stages), the runner **queues phase 2 by itself** (`payload = {"phase": 2, "auto": True}`). Phase 2 can also be queued by a person with `POST /books/{book_id}/continue` (`services/books.continue_book`; refused if the book is finished or a job for it is already queued or running).
- After every pipeline job the book's state is set to `review` (unless it is `finished`).
- A book in state `finished` is not processed: the job stops with a `gate_blocked` event saying an administrator must reopen it.
- After phase 2, or after any job on a supplementary book, the runner counts the open items of the case's re-tally queue (`v_retally_queue`) and writes the number to `job.progress.retally_queue`.

### Phase 1, charge sheet book

`ingest → ocr → compare → llm_read → page_layer → index → boundaries → duplicates → segments → llm_segments → chunks`

### Phase 1, supplementary book

`ingest → ocr → compare → llm_read → page_layer → duplicates → segments → llm_segments → chunks`

(no `index` and no `boundaries`: a supplementary book has no index and no report of its own)

### Phase 2, charge sheet book

`extract → llm_extract → seizure → memo_spans → llm_seizure → llm_doubts → llm_second_pass → seizure_tidy → heading_check → people → entities → handover → tally → index_tally → llm_index → final_check → chunks`

(`heading_check`, added 6 December 2026, D-40: a page's own printed heading beats a label the index, a memo reading or the model gave it; it also runs in phase 1 after `llm_segments`. `entities`, added 6 December 2026, D-37: places, banks, police stations, courts, offices and companies grouped across spellings; rules only. See `entity_checks.md`.)

### Phase 2, supplementary book

`supplied_papers → handover → entities → tally → doubts → chunks`

(`supplied_papers`, added 6 December 2026, D-39: the file is divided into whole papers by rules before the supplied items are made. See `supplied_papers.md`.)

(rules only: no stage of phase 2 of a supplementary book calls the model)

### Stages that exist but are in no phase

These run only when a job names them in `payload.stages`. No code in `backend/app` was found that makes such a job **[not verified how an operator creates one]**.

| stage | what it does | model? |
|---|---|---|
| `llm_sublists` | reads again ONLY the papers whose sub-list (persons named in a statement, panch witnesses, articles sent to an expert, parade witnesses) is still empty | model |
| `llm_extract_all` | reads EVERY paper again, also those already read with success ("on purpose only", says the code) | model |
| `llm_retry` | reads again ONLY the papers whose last model call failed | model |
| `tidy_parts` | joins the pieces of one statement into one row (also runs inside `llm_extract`) | rules only |

---

## 4. Diagram

```mermaid
flowchart TD
    U[Upload PDF] --> Q1[job queued: phase 1]
    Q1 --> W[worker claims the job]
    W --> P1{book kind?}
    P1 -- charge sheet --> CS1[ingest, ocr, compare, llm_read*, page_layer, index, boundaries, duplicates, segments, llm_segments*, chunks]
    P1 -- supplementary --> SP1[ingest, ocr, compare, llm_read*, page_layer, duplicates, segments, llm_segments*, chunks]
    CS1 --> Q2[phase 2 queued by itself]
    SP1 --> Q2
    Q2 --> P2{book kind?}
    P2 -- charge sheet --> CS2[extract, llm_extract*, seizure, memo_spans, llm_seizure*, llm_doubts*, llm_second_pass*, seizure_tidy, people, handover, tally, index_tally, llm_index*, final_check, chunks]
    P2 -- supplementary --> SP2[supplied_papers, handover, entities, tally, doubts, chunks]
    CS2 --> R[book state: review]
    SP2 --> R
    R --> F{finish requested by a person}
    F -- database gate passes --> D[book state: finished]
    F -- gate refuses --> R
```

`*` = the stage calls the Claude model (when the model is switched on).

The same in plain text:

```
UPLOAD ──> job (phase 1) ──> worker
             │
             ├─ charge sheet:  ingest > ocr > compare > [llm_read] > page_layer > index > boundaries
             │                 > duplicates > segments > [llm_segments] > chunks
             └─ supplementary: ingest > ocr > compare > [llm_read] > page_layer > duplicates > segments
                               > [llm_segments] > chunks
             │
             v  (phase 2 queued automatically)
             ├─ charge sheet:  extract > [llm_extract] > seizure > memo_spans > [llm_seizure] > [llm_doubts]
             │                 > [llm_second_pass] > seizure_tidy > people > handover > tally > index_tally
             │                 > [llm_index] > final_check > chunks
             └─ supplementary: handover > tally > doubts > chunks
             │
             v
          state 'review'  ──(a person asks to finish)──>  database finish gate  ──>  'finished'

[ ] = calls the Claude model
```

---

## 5. What each stage does

The source of each line is the module docstring (and where needed the code) of the file named.

| stage | file | rules or model | what it does, in plain English |
|---|---|---|---|
| `ingest` | `pipeline/s1_ingest.py` (`render_pages`) | rules | Makes one image per page (at `ALIP_RENDER_DPI`, default 300), the image's hash, and notes whether the page has a text layer. The page rows were already made by the upload. |
| `ocr` | `pipeline/s2_ocr.py` | rules (local OCR programs) | Reads every page with each configured engine (default `tesseract` and `paddle`, languages `eng+hin+mar+guj`). One reading per page per engine; a reading is never overwritten. A **typed page** (real text in the PDF, no scan under it) is read from that text alone (`pdftext`) and is not sent to OCR (decision D-19). A page with fewer than two readings gets an issue; an engine that is not installed is reported as an issue. |
| `compare` | `pipeline/s3_compare_ocr.py` | rules | Lines up the two readings word by word **by their position on the page** and stores every difference. A difference that involves a digit **always** becomes an issue. A page whose share of agreeing words is below the "poor page" threshold (default 0.80, a starting guess) gets an issue. |
| `llm_read` | `pipeline/s8b_llm.py` (`read_pages`) | **model** | A third reading of hard pages: pages with a `poor_page` issue, or fewer than two readings with words, or an OCR engine's average confidence below `ALIP_OCR_LOW_CONF_WORD` (default 60); never a page whose PDF text layer (`pdftext`) has words, and never a page already read by the model. The page image is sent. The reading is stored beside the others (engine `claude`) and overwrites nothing. At most `ALIP_LLM_MAX_VISION_PAGES_PER_BOOK` (default 300) pages per book. |
| `page_layer` | `pipeline/s1_ingest.py` (`detect_page_layer`) | rules | Finds the printed page number (top lines first, then bottom lines) and the typed-part counter ("Page N of 50"). Raises an issue where the offset between file page and printed page changes, or where no number is found. File page, printed page and typed-part page are never mixed. |
| `index` | `pipeline/s4_index.py` | rules | Reads the police's index rows (serial, particulars, page) by a row pattern, each stored exactly as read. A row points at a file page only when a page of the book carries that printed number; nothing is estimated. Anomalies (repeated serial, missing serial, row without page, out of order, not resolved) are recorded. A book without an index writes nothing. |
| `boundaries` | `pipeline/s5_boundaries.py` | rules | Finds where each report (charge sheet) starts and ends: a title cue on the first lines plus at least two header fields on the same page (cues in `rules/segment_cues.yaml`). Every boundary keeps its evidence (page and words) and is a suggestion. A "supplementary" or "further" title is linked to the earliest report of the same FIR; if there is none, the report is stored as type `other` with an issue. If the book already has boundaries, nothing is added. If no page looks like a first page, the whole file is put under a report as a suggestion with an issue. |
| `duplicates` | `pipeline/s6_duplicates.py` | rules | Links repeated pages, never deletes them: **exact** (same image hash or same text hash) and **near** (text similarity at or above 0.90, a starting guess; with an issue). Searched inside the book and across all books of the case. |
| `segments` | `pipeline/s7_segments.py` | rules | Gives pages a suggested code (span) when a cue from `segment_cues.yaml` is on the page's top lines, or when an index row points at the page. A supplementary book is labelled M33. A page with no cue is not guessed: it becomes X02 (blank), X03 (exact duplicate) or X99 (unclassified). Suggests the status PRESENT or MISFILED where the spans decide it; a code with no span is left without a status row. |
| `llm_segments` | `pipeline/s8b_llm.py` (`classify_pages`) | **model** | Proposes a code for single X99 pages that have text (in a charge sheet book only when the page lies inside a report). Neighbouring pages with the same code are joined into one suggested span, unless the model says a new paper starts. |
| `chunks` | `rag/chunking.py` (`build_book`) | rules (local) | Builds the search index: one document per book, one section per span, one leaf per numbered paragraph / table row / heading / block of prose; a leaf never crosses a page. Raises an error if the leaves of a page do not add up to the page text. The vectors are made on the server (embedder `hashing` by default, or `bge_m3_onnx`; `config.py`). |
| `extract` | `pipeline/s8_extract.py` | rules | Reads the 22 part tables (the "23 parts") inside each span that belongs to a report, suggested or confirmed. Only what a fixed phrase or pattern can find (numbers, dates, sections, numbered lists, headings); everything else is left empty. Every row carries its span, file page and exact words. Spans a person worked on, spans that are only copies of earlier pages, and spans the model has already read with success are skipped. Two different readings of one header field are both kept and raise an issue; a statement dated after its report raises an issue. |
| `llm_extract` | `pipeline/s8b_llm.py` (`extract_parts`) | **model** | Asks the model for rows of the part tables of each paper not yet read with success. Rows must pass the proof gate (see `llm_prompts.md`). Where the model's rows pass, the rule's unconfirmed rows for the same paper and table are removed. Then the pieces of one statement are joined (`tidy_statements`). |
| `seizure` | `pipeline/s9_seizure.py`, `pipeline/s9_memos.py` | rules | Reads the seizure list from the charge sheet itself, **memo by memo** (D-25): a memo starts at a heading with its number and runs over the pages that follow. Each numbered article line becomes one `seized_item` exactly as written, with its page, its kind (keyword), original/xerox (from the wording only), date, amount and identifiers. Panch witnesses are not articles. Numbered lines not taken as articles are reported as an issue. A CD, pen drive or floppy is a physical object; only what is written about it is stored. |
| `memo_spans` | `pipeline/s9b_memo_spans.py` | rules | Makes each panchnama ONE M23 span over all its pages (D-29); a memo whose heading says "search" also gets an M22 span as a child. An index page with another label becomes M09; a property-list page of the charge-sheet form labelled as a panchnama becomes M02. Nothing is read again. |
| `llm_seizure` | `pipeline/s8b_llm.py` (`seizure_items`) | **model** | Asks the model for the articles of each memo not yet read with success. An article already stored (same number, same first words) is not stored again. |
| `llm_doubts` | `pipeline/s12b_doubts.py`, then `pipeline/s8c_llm_review.py` (`second_opinion`) | rules, then **model** | First the doubts are raised (see `doubts` below). Then each label with an open doubt of kind `label_words_missing`, `label_disagreement` or `index_label_mismatch` is put to the model once, with the doubt. If the model names another code and proves it with words on the page, the label is changed in the model's name, the values a machine read under the old label are removed, and the paper is marked to be read again. If it keeps the label, the doubt stays for a person. |
| `llm_second_pass` | `pipeline/s8b_llm.py` (`extract_parts`, `seizure_items`, `clear_settled_failures`) | **model** | Tries once more whatever the model failed on or never reached in this run (and papers relabelled by `llm_doubts`). A paper already read with success is not read or paid for again; with nothing to do no call is made. Removes "the model FAILED" notices that are no longer true. |
| `seizure_tidy` | `pipeline/s9_seizure.py` | rules | The seizure stage again, after the model: an article the rules and the model both stored is kept once, and every machine row's fields are read again (D-36). |
| `people` | `pipeline/s9c_people.py` | rules | Groups every person's name the case's tables hold into people (D-35), by the rules in `domain/names.py` (see `rules_and_cues.md`). An uncertain pair is proposed to a person; a person's decision is kept and obeyed on every run. |
| `handover` | `pipeline/s10_handover.py` | rules | Turns each supplied paper into a `handover_item`: every M33 span, and in a charge sheet book also the papers filed with the report (M12, M13, M28; D-21). One `handover_event` per book: mode `paper` dated with `received_on` for a supplementary book, mode `in_chargesheet_bundle` pointing at the charge sheet book's own pages. Records what each paper IS and the numbers it bears AS ITS OWN (D-30). |
| `tally` | `pipeline/s11_tally.py` | rules (pass 4 uses the local embedder) | One tally line per seized article: was it supplied, where, and why. Four passes (see `rules_and_cues.md`). Looks in the charge sheet bundle first, then supplementary books, oldest first. Also lists supplied papers no memo lists (`UNLISTED`) and suggests the M33 status of each report. |
| `index_tally` | `pipeline/s4b_index_tally.py` | rules | For every line of the police's index: was the paper found among the uploaded files, where, and on what ground (FOUND / PROBABLE / NOT_FOUND). The police's handwritten serial mark on a page ("S. No 97") comes first; then memo number, person's statement, arrest form, charge-sheet form or FIR by number, complaint by its maker; otherwise same date and similar title (PROBABLE only). The index is not used to label pages. |
| `llm_index` | `pipeline/s8c_llm_review.py` (`locate_index_lines`) | **model** | Index lines still NOT_FOUND are put to the model with the list of papers found in the files. A placing is stored as PROBABLE with the paper's own words; a line the model cannot place is marked and not asked again while the files and papers are unchanged. |
| `doubts` / `final_check` | `pipeline/s12b_doubts.py` | rules | Raises an issue on each unconfirmed label a check found something against: `label_disagreement`, `label_other_paper`, `label_without_proof`, `labels_overlap`, `index_label_mismatch`, `label_words_missing`. A label nothing speaks against is accepted automatically (D-31). `final_check` is the same stage run again at the end of phase 2. |

When the model is switched off (`ALIP_LLM_ENABLED` false, or no API key), every model stage returns at once with "the language model is off; rules only" and the system runs on rules alone (`s8b_llm._off`). When 3,000 calls (`ALIP_LLM_MAX_CALLS_PER_DAY`) have been made in the last 24 hours, the model stages stop and say so (`s8b_llm._over`).

---

## 6. The gates

### Gates between stages

Source: `backend/app/pipeline/runner.py` (`_gate_*` functions and the `STAGES` table).

Before each stage the runner asks the database one question. If the answer lists a reason, the stage does not start, a `gate_blocked` event is written with the reason, the book goes to state `review` and the job ends with status `waiting_review`.

| gate | asks | used before |
|---|---|---|
| `_gate_pages` | Does the book have exactly as many page rows as its page count? | `ingest` |
| `_gate_images` | Does every page have a rendered image and its hash? | `ocr` |
| `_gate_readings` | Does every page have at least one reading? | `compare`, `page_layer`, `chunks`, `llm_read` |
| `_gate_report_identified` | (charge sheet books only) Has at least one report been placed in this book (`charge_sheet_extent`)? If not: "add one on the Bundle screen". | `extract`, `llm_extract`, `llm_sublists`, `llm_extract_all`, `llm_retry`, `llm_second_pass` |
| none | always passes | every other stage |

### The finish gate (in the database)

Source: `backend/app/db/sql/0023_automatic_acceptance.sql` (`book_finish_gate`, replacing the earlier versions in 0004 and 0011), `backend/app/services/books.py` (`finish_book`).

A person asks to finish a book (`POST /books/{book_id}/finish`). The database itself refuses unless ALL of these hold:

1. the number of page rows equals the book's page count;
2. no page is without a span (`check_pages_without_span`);
3. no page is only in X99 (`check_x99_not_empty`);
4. no page has a label that needs a person, and every page has an accepted or confirmed label (`check_pages_needing_a_person`);
5. no required status row is missing for the reports in the book (`check_missing_segment_status`);
6. no status contradicts the spans (`check_status_without_span`, `check_span_contradicts_status`);
7. no open issue of the book needs a person (`v_issue_needing_person`; which kinds need a person is the table `issue_kind_policy`);
8. `finished_by` (the person) is given.

A finished book is frozen: the runner will not process it until an administrator reopens it (`POST /books/{book_id}/reopen`).

### Automatic acceptance (D-31)

Source: `0023_automatic_acceptance.sql`. Each label (span) is in one of three states (`v_span_review`):

- **confirmed**: a named person confirmed or corrected it (`confirmed_by` is always a person; the database refuses `system:`, `rule:`, `ml:` and `llm:` there);
- **needs_person**: the code is X99, or an open issue that needs a person is attached to it;
- **auto**: accepted automatically, because no check found anything against it.

---

## 7. Command-line commands

Source: `backend/app/cli.py`. Run as `python -m app.cli <command>` from the `backend` folder.

| command | what it does |
|---|---|
| `migrate` | applies the database migrations (alembic upgrade head) |
| `create-admin` | creates the first administrator from `ALIP_BOOTSTRAP_ADMIN_USERNAME` / `ALIP_BOOTSTRAP_ADMIN_PASSWORD`; does nothing if an administrator exists |
| `setup-app-role` | (in the code, not in the help text) creates or updates the database role `alip_app` from `ALIP_APP_DB_PASSWORD` (24 or more letters and digits); `alip_app` owns nothing and may only insert into and read `audit_log` |
| `run-jobs` | runs every queued job in this process, then exits (for small machines and tests) |
| `check <case label>` | prints the zero-row check summary of a case; exit code 0 only if every count is zero |
| `merge-reports <case id> <report id to keep> <ids to merge, comma-separated>` | makes one report of pieces taken for several reports (D-34); the merged boundary is left unconfirmed |
| `retally <case id \| case label \| all>` | from the stored page texts only, **no model call and no page read again**: the seizure list of each charge sheet book again, the people of the case, the supplied papers of every book, the kinds of seized articles, the tally, the index tally, and the doubts of every book (after removing model-failure notices that are no longer true). A person's decisions are not touched. |
| `remove-pages <book id> <file pages> <reason> [--dry-run]` | takes stray pages out of an uploaded file for good (D-41): the stored PDF without them, every later page one up everywhere, spans and supplied papers shortened, page images renamed, audit log entry; then page numbers, near duplicates, `retally` and the search index redone. No model call. |
| `verify-files` | re-hashes every stored original and compares it with the SHA-256 in the database |
| `verify-audit` | recomputes the audit log's hash chain |
| `openapi <file>` | writes the OpenAPI description of the API to a file |

The worker is a separate command: `python -m app.worker`.

---

## 8. Where the code's own descriptions are out of date

Found while writing this page; reported, not changed:

- The docstring at the top of `backend/app/pipeline/runner.py` lists phase 1 as `ingest -> ocr -> compare -> page_layer -> index -> boundaries -> duplicates -> segments -> chunks` and phase 2 as `extract -> seizure -> handover -> tally -> chunks`, and says finishing "still requires a person's confirmation of every page". The `PHASES` table in the same file (used above) has more stages, and the finish gate of migration 0023 no longer asks for a person's confirmation of every page.
- The docstring of `backend/app/pipeline/ocr/engines.py` says the `claude` third reading is "DESIGNED ... but NOT BUILT". It is built: `s8b_llm.read_pages` (stage `llm_read`).
- The comment in `backend/app/config.py` above the model settings says "a person still confirms"; since D-31 a label nothing speaks against is accepted automatically. Values in the part tables still show as not confirmed until a person confirms them (D-31 text in `docs/DECISIONS.md`).
