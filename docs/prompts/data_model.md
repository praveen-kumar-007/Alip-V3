# The main tables of the ALIP v3 record

One line for each table a reader of the record meets, with the migration file that makes it. All tables live in the PostgreSQL schema `alip`. The migrations are in `backend/app/db/sql/` and run in number order; `0001_core.sql` is Appendix C of the specification, copied without changing a rule, and later files only add to it. Read on 6 December 2026.

Two rules hold across the record (from the migrations and `CLAUDE.md`):

- **Every fact carries its proof**: the span, the book, the FILE page (`page_ref`, the position in the PDF, never the printed page) and the exact words (`value_as_written`). The database refuses a part-table row without them.
- **`confirmed_by` always means a person.** The database refuses a confirmation whose name begins with `system:`, `rule:`, `ml:` or `llm:`. A machine writes its name in `created_by` / `suggested_by` instead (`rule:<name>` for our rules, `llm:<model>` for the Claude model). Nothing is overwritten: a correction is a new row that the old row's `superseded_by` points to.

---

## 1. Case, report and file

| table | made by | what one row is |
|---|---|---|
| `court_case` | 0001 (+0004) | One case: its label (unique), court and notes. |
| `case_member` | 0003 | Which user may open which case (administrators see every case). |
| `fir` | 0001 (+0005) | One FIR of a case: number, date and time, police station; 0005 adds the FIR particulars of part 6 (place, amount, offence dates, delay, with proof columns). |
| `charge_sheet` | 0001 (+0004) | One report (charge sheet, supplementary or further report, closure report): label (e.g. "CS 146/02"), number, date, type, and which earlier report it supplements; 0004 adds the header fields (police station, district, court, IO's name and rank, submission, signing, forwarding and court-receipt dates). |
| `charge_sheet_number_variant` | 0001 (+0004) | Every written form of a report's number or date, with its page; variants are never merged; at most one accepted per report and kind. |
| `charge_sheet_extent` | 0004 | Where a report lies: one report can spread over many books and one book can hold many reports. Start and end page with the evidence (signal, page, words) and a score; a suggestion until a person confirms. |
| `charge_sheet_change` | 0004 | What a later report changes against an earlier one (adds or drops an accused, a section, evidence ...), with its page. |
| `charge_sheet_seizure` | 0001 | Which seizure memo belongs to which report, and how (`FILED_HERE`, `RELIED_NOT_REPEATED`, `COPY_ONLY`, `MENTIONED_ONLY`). |
| `fact_source` | 0009 | The proof of a header field that is a column of `charge_sheet` or `fir` (report number, report date, police station ...): one row per field per reading, with span, page and exact words. Two readings that differ are both kept and raise an issue (view `check_header_field_conflict`). The model's "report_header" answers are stored here. |
| `book` | 0001 (+0004) | One uploaded PDF: case, kind (`chargesheet` or `supplementary`), file name, SHA-256, page count; for a supplementary book also `received_on` and `for_charge_sheet_id` (both required). 0004 adds the stored path, size, uploader and state (`uploaded`, `processing`, `review`, `finished`, `failed`). The file's identity can never change after upload (trigger); a book can be finished only through the database's finish gate (trigger `book_finish_gate`, last version in 0023). |
| `page` | 0001 (+0004, 0011, 0015) | One page of a book: FILE page, printed page (and the offset between them, computed by the database), typed-part counter, text and image hashes, image path, whether it has a text layer, is blank, its ink ratio, and whether it is a typed page read from its own text (`typed_text`). |
| `page_ocr` | 0001 (+0004) | One reading of one page by one engine (`tesseract`, `paddle`, `easyocr`, `claude`, `pdftext`): the text, average confidence, the words with their boxes, engine version. A reading is never overwritten (trigger). |
| `page_duplicate` | 0001 (+0004) | A link from a repeated page to its first occurrence: `exact` or `near`, with similarity and method. Pages are linked, never deleted. |
| `ocr_disagreement` | 0001 (+0004) | One place where the two readings of a page differ: both readings, the word box, whether a digit is involved (then an issue is required), and a person's chosen reading. |

## 2. Labels: segments and statuses

| table | made by | what one row is |
|---|---|---|
| `segment_code` | 0001, seeded by 0002, 0020, 0021 | One code (M01 ... M33, X01 ... X99): family, name, parts it feeds, whether required, whether it is a column inside the M02 form. Listed in `rules_and_cues.md`. |
| `status_value` | 0001 | The nine statuses and whether each needs a span or must name another report. |
| `segment_span` | 0001 (+0004) | A label: one code over a run of pages (`start_page`-`end_page`, or the top or bottom of a page) in one book, under one report (only X codes and M33 may have no report). Keeps the rule or model that suggested it, the evidence page and words, a score, a note; a child span (`parent_span_id`) is never read by itself. |
| `segment_status` | 0001 (+0004) | The status board: one row per report per required code, with the status (PRESENT, MISSING, MISFILED ...), the other report where the status names one, a note, who suggested and who confirmed it. |
| `thing_kind` | 0021 | The plain words for the kind of a seized or supplied thing (object, vehicle, cheque, contract note, register, minute book, resolution, bank statement, letter, photograph, 65B certificate, other, covering letter), and whether it is a physical object. Replaced the codes M33A-M33M. |

## 3. The part tables (the "23 parts")

Source: `backend/app/db/sql/0005_extraction.sql`; the list `EXTRACTION_TABLES` in `backend/app/pipeline/s8_extract.py`; the part names `PART_OF_TABLE` in `backend/app/api/routes_review.py`.

There are **22 tables** in `EXTRACTION_TABLES`. The 0005 file says: "Parts 1 to 4 and 23 live in `document_index_item`, `page`, `charge_sheet` and its satellite tables", and part 6 also in columns of `fir`. Each of the 22 tables has the same proof columns: `span_id`, `book_id`, `page_ref` (FILE page, at least 1), `region`, `value_as_written` (not empty), `value_normalised`, `confidence` (0 to 1), `created_by`, `confirmed_by` / `confirmed_at` (a person only), `superseded_by`, `created_at`, plus `case_id` and `charge_sheet_id`.

| table | part (from `PART_OF_TABLE`) | fed by codes (0005 comment) | its own columns (0005) |
|---|---|---|---|
| `complainant` | 5 Complainant / informant | M02, M11 | person_id, person_name, capacity, organisation, authority_doc, address |
| `fir_section` | 6 FIR sections | M03 | fir_id, act, section, section_as_written |
| `charge_sheet_offence` | 7 Offences and sections | M06 | act, section, section_as_written, in_fir, added_or_dropped, accused_person_id, flag |
| `charge_sheet_accused` | 8-9 Accused (sent up / not sent up) | M04, M05 | person_id, list, no_in_sheet, name, alias, relative, age, occupation, address, arrest_dt, custody_status, remand_dates, bail_details, sections, reason, proof_of_effort |
| `charge_sheet_property` | 10 Property | M10 (+M23, M25) | item, quantity, found_from, found_on, found_by, sent_to, source_memo, is_not_stated |
| `charge_sheet_witness` | 11 Witness list | M08 | person_id, lw_no, name, role, address_or_post, subject, pw_no, statement_ref |
| `fact_event` | 12 Brief facts | M07 | event_date, event_date_as_written, actor, act, amount, amount_label, instrument, role |
| `statement` | 13 Statements | M14, M15, M16, M17 | kind, maker, maker_person_id, recorded_on, recorded_on_as_written, recorded_by, place, start_page, end_page, full_text, withheld_portion |
| `statement_mention` | 13 Persons named in statements | M14-M17 | statement_id, person_name, person_id, sentence |
| `expert_report` | 14 Expert reports | M26, M27 | report_kind, author, designation, report_date, report_no, conclusion, is_government_expert, start_page, end_page |
| `expert_report_item` | 14 Items examined | M26, M27 | expert_report_id, item, question |
| `electronic_certificate` | 15 Electronic-record certificates | M29A | record, certifier, designation, device_or_system, cert_date, found, searched |
| `panchnama` | 16 Panchnamas | M21, M22, M23, M24 | kind, memo_no, memo_date, memo_date_time_as_written, place, source_person, observations, sealed, sent_to, by_other_agency, seizure_id, start_page, end_page |
| `panch` | 16 Panch witnesses | M21-M24 | panchnama_id, seizure_id, person_id, name, address |
| `custody_event` | 17 Arrest, custody, remand, bail | M04, M18, M19, M30 | event, person_id, person_name, event_date, event_date_time_as_written, crime_no, authority, days, order_event_id |
| `custody_movement` | 16 Seizure receipts / custody of articles | M25 | receipt_no, receipt_date, article, deposited_with, withdrawn_for, seized_item_id, referred_only |
| `identification_parade` | 18 Identification parade | M31 | parade_date, conducted_by, suspect, dummies, result, is_request_only |
| `identification_parade_witness` | 18 Parade witnesses | M31 | parade_id, witness_name, person_id, identified |
| `medical_examination` | 19 Medical examination | M20 | doc_kind, person_name, person_id, examined_on, doctor, purpose, findings |
| `case_diary_entry` | 20 Case diary | M32 | diary_no, entry_date, summary, persons |
| `annexure_document` | 21 Documentary annexures | M11, M12, M13, M28 | doc_type, title, mark, doc_date, author, numbers, amount, start_page, end_page, mentioned_only |
| `sanction` | 22 Sanction | M29B | accused, authority, sanction_date, offences, found, searched |

(The list "fed by codes" is the comment of 0005. The codes the Claude model is asked to fill for each code are `TABLES_FOR_CODE` in `s8b_llm.py`, shown in `llm_prompts.md`; the rules' own extractors are `EXTRACTORS` in `s8_extract.py`, one for each of these codes: M01, M02, M03, M11, M12, M13, M14, M15, M16, M17, M18, M19, M20, M21, M22, M23, M24, M25, M26, M27, M28, M29A, M29B, M30, M31, M32.)

## 4. Seizure list (from the charge sheet)

| table | made by | what one row is |
|---|---|---|
| `seizure` | 0001 (+0006, 0017, 0018) | One seizure memo (panchnama) over all its pages: memo number, date, place, the person seized from, the IO, the code it was read from (M10, M22, M23 or M25), its span, first and last FILE page, where its number was read, and a note on pages joined to it. Unique per case, memo number and date. |
| `seized_item` | 0001 (+0006, 0019) | One article of a memo EXACTLY AS WRITTEN: item number as written, description untouched, kind (`thing_kind`), original / xerox / unknown with the words that decided, quantity, date, amount (each also as written), pages stated, the details it states about itself (`details`: bank, period, pages), "not specified" flag, a vector for the likeness pass, its span, book and FILE page (required). A cheque book can be a parent item of its cheques. |
| `doc_identifier` | 0001 (+0006) | One identifier (cheque, contract note, account, serial, resolution, other) of ONE seized article or ONE supplied paper, with the written and the normalised form and its page. The same identifier on two seized articles is a conflict that a person decides (`conflict_decision`). |
| `item_physical` | 0006 | What is written ON a physical object (seized or supplied): object type, label text, make, capacity, serial number, seal or memo number, colour, condition. There is no column, table or code path for the object's contents. |
| `item_cheque`, `item_contract_note`, `item_register`, `item_minute_book`, `item_document` | 0006 | Fields of one kind of thing (cheque number, amount, date, bank, account; note number and date; register name and period; meeting date and resolution number; title, date, sender, reference ...), for either side. The migration calls them "design; not in the tested core". A search of `backend/app` found no stage that writes to these five tables; only `services/purge.py` names them (to delete). `item_physical` IS filled (stages `seizure`, `llm_seizure`, `handover`). |
| `conflict_decision` | 0001 | A person's decision on one identifier found on two or more seized articles: same item, two items, OCR error, or genuine irregularity. |

## 5. What was supplied (handover)

| table | made by | what one row is |
|---|---|---|
| `handover_event` | 0001 (+0006) | One handing over: for a supplementary book, mode `paper`, dated with the book's `received_on`; for a charge sheet book, mode `in_chargesheet_bundle`, pointing at that book. Other modes allowed by the table: `cd`, `pen_drive`, `email`, `inspection_only`, `not_supplied`. Also who handed over, to which accused, covering letter, receipt, court order. One event per book. |
| `handover_item` | 0001 (+0006) | One supplied paper or thing: kind, original / xerox / unknown with the words that decided, description, its span, book and pages, date, amount, a vector, and `extra_fields` (among them `own`: what the paper IS and the numbers it bears as its own, D-30; and `details`). |

## 6. The tally

| table | made by | what one row is |
|---|---|---|
| `tally` | 0001 (+0006) | One line per seized article (and one per supplied paper no article refers to): status `MATCHED`, `PARTIAL`, `PROBABLE`, `NOT_SUPPLIED`, `UNLISTED` or `REJECTED`; the pass (1-4) and similarity; the pages or numbers missing (required for PARTIAL); the reason in words (`matched_on`); the two texts side by side; who confirmed it (a person). A likeness (pass 4) cannot be MATCHED without a person, and must show its score and the matching text. |
| `tally_reference` | 0001 (+0006) | One place where the article was found: the supplied paper, the pass, similarity, the reason, and the result. An article found in two places has two references and is counted once. |
| `tally_history` | 0006 | Every change of a tally line, so an earlier position can be reconstructed. |

## 7. People

| table | made by | what one row is |
|---|---|---|
| `person` | 0001 (+0004) | One person (or organisation) of a case, with the name shown for it (`canonical_name`) and notes (each joining of a written name with its reason). Made afresh by the stage `people` on every run (0025 comment). |
| `person_name_variant` | 0004 | One written form of a person's name, with its book and FILE page and a role hint. Every spelling keeps its page. |
| `person_merge_suggestion` | 0004 | Two people the rules think MAY be one, with a score and the reason; a person decides (`same_person` / `different_people`). |
| `person_name_decision` | 0025 | A person's decision about two written names (same person or different people), kept by the NAMES (not by person rows, which are made afresh), and obeyed on every run. |

## 8. Issues and review

| table | made by | what one row is |
|---|---|---|
| `issue` | 0001 (+0004) | One finding: kind, severity, the page / span / book / report / case it concerns, a description, details, and status `open`, `resolved` or `rejected` (a resolution must name who resolved it). A `dedupe_key` makes a re-run raise the same finding once. |
| `issue_kind_policy` | 0023 | For each kind of issue, whether it waits for a person, and why. Yes where the machine may be wrong (two readings conflict, a value was not read, a step failed: e.g. `label_disagreement`, `ocr_digit_disagreement`, `llm_calls_failed`, `page_illegible`); no for a finding about the papers themselves (e.g. `statement_after_report`, `near_duplicate`, `section_flag`, `property_not_specified`). A kind not listed waits only if its severity is high. A lawyer may change a row. |
| `review` | 0004 | One decision of a person (confirmed, corrected, rejected) on an issue, a span or another row, with a note. |

Useful views (not tables): `v_issue_needing_person` (open issues that wait for a person), `v_span_review` (each label: confirmed / auto / needs_person, with the reasons), `v_coverage_confirmed` (per book: pages covered, confirmed, in X99, needing a person, accepted automatically), and the zero-row checks `check_*` (each must return no rows; `check_summary` and `check_summary_ext` count them). All in 0001, 0004, 0006 and 0023.

## 9. The police index and the search index

| table | made by | what one row is |
|---|---|---|
| `document_index_item` | 0001 (+0004, 0016, 0020) | One line of the police's own index (list of documents), exactly as read: serial, particulars, printed page and page range, the "Nos." (pages stated), date as written, the index page it was read from, the file page it resolves to, any anomaly; and the index tally's answer (0020): `FOUND`, `PROBABLE` or `NOT_FOUND`, the book and pages where it was found, and how (`found_how`, in words). |
| `chunk` | 0007 | The search index, three layers as in ALIP v2: one document per book, one section per span, one leaf per paragraph / table row / heading. Only leaves carry a vector and keyword entries; every leaf cites FILE pages of its book. |
| `chunk_version`, `chunk_term` | 0007 | Which version of a book's index is searched; the keyword postings of each leaf. |
| `answer_trace` | 0007 | Every question asked of the search, what was retrieved and answered, and what the grounding gate removed. |
| `statute_section`, `statute_not_found` | 0008 | The law table copied from Appendix A of the specification (every row loaded unverified, marked [verify]); and the sections met in the papers that the table does not hold. |

## 10. Running the pipeline

| table | made by | what one row is |
|---|---|---|
| `job` | 0003 | One piece of background work (`pipeline`, `retally`, `reindex`; `export` is allowed by the table but not run): case, book, payload (phase, or named stages), status (`queued`, `running`, `waiting_review`, `done`, `failed`, `cancelled`), current stage, attempts (default at most 3), lock and heartbeat, last error, progress. |
| `job_event` | 0003 | One event of a job: stage, level (`started`, `ok`, `warn`, `gate_blocked`, `failed`), message and its numbers. |
| `llm_call` | 0010 (+0024) | One call to the Claude model: purpose, model, tokens (and cache tokens), stop reason, rows returned, kept, discarded for lack of proof, refused by the database, error. The text sent is not stored here. |
| `audit_log` | 0003 | Append-only, hash-chained record of who did what (upload, finish, confirm ...); the app's database role may only insert and read it. |
| `app_user`, `app_session` | 0003 | Users and their roles; sessions (only the SHA-256 of the session token is stored). |
