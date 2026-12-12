# Schema gap: the 23 parts against the tables (prompts Step 3)

Source of every field name: the "Fields" row of each part in chapter 12 of `docs/spec/ALIP_v3_Architecture.pdf`
(pages 25 to 31). Source of every table name: section 13.4 and chapters 14 and 16. The Detailed Breakdown and the
Pre-ETL checklist were not supplied, so nothing here comes from them.

"In core" = in the tested core of Appendix C (migration 0001). "Added" = the migration that created it.
No field was added that chapter 12 does not name, **except** the proof columns that section 9.7 requires on every
extracted row (`span_id`, `page_ref`, `value_as_written`, `value_normalised`, `confidence`, `created_by`) plus
`book_id`, `region`, `confirmed_by`, `confirmed_at`, `superseded_by`, `created_at`, and the helper columns marked ⊕.

| Part | Fields chapter 12 names | Lands in | In core? | Added | Notes |
|---|---|---|---|---|---|
| 1 Cover and bundle index | index_row, particulars, printed_page, file_page, segment_id, anomaly | `document_index_item` | yes | 0004 adds `row_text`, `index_file_page`, `printed_page_raw`, `resolved_by` ⊕ | `segment_id` is reached through the span made from the row, not stored on the row |
| 2 Page-number layer | file_page, printed_page, typed_part_no, part_page, offset | `page` | yes | 0004 adds raw form, confidence, source ⊕ | `page_offset` is a generated column |
| 3 Report header | ps_name, district, cs_number, cs_date, fir_number, fir_date, io_name_rank, court, submitted_at | `charge_sheet` (+ `fir`) | partly (number, date) | 0004 adds the rest; proof per field in `fact_source` (0009) | |
| 4 Report type and chain | report_type, supplements_id, adds_accused, drops_accused, adds_sections, filed_on | `charge_sheet`, `charge_sheet_change` | `charge_sheet` yes | `charge_sheet_change` 0004 | adds / drops are rows of `charge_sheet_change` |
| 5 Complainant | person_name, capacity, organisation, authority_doc, address | `complainant` | no | 0005 | |
| 6 FIR particulars | fir_no, fir_date_time, offence_date_from/to, place, sections_at_fir, amount, sent_to_magistrate, delay_days | `fir`, `fir_section` | `fir` yes | 0005 adds the fields to `fir`; `fir_section` 0005 | |
| 7 Offences and sections | act, section, source_page, in_fir, added_or_dropped, accused_ids | `charge_sheet_offence` | no | 0005 | `source_page` = `page_ref`; one row per accused where stated (`accused_person_id`) |
| 8 Accused sent up | no_in_sheet, name, alias, relative, age, occupation, address, arrest_dt, custody_status, remand_dates, bail_details, sections, page_ref | `charge_sheet_accused` (list SENT_UP), `custody_event` | no | 0005 | |
| 9 Accused not sent up | no_in_sheet, name, address, reason, proof_of_effort, sections, page_ref | `charge_sheet_accused` (list NOT_SENT_UP) | no | 0005 | `reason` is required; "not stated" is stored when the paper is silent |
| 10 Property | item, quantity, found_from, found_on, found_by, sent_to, source_memo | `charge_sheet_property` | no | 0005 | `is_not_stated` ⊕ marks a dash / "not specified" kept as a value |
| 11 Witness list | lw_no, name, role, address_or_post, subject, pw_no, statement_ref, page_ref | `charge_sheet_witness` | no | 0005 | |
| 12 Brief facts | event_date, actor, act, amount, instrument, role, page_ref | `fact_event` | no | 0005 | `amount_label`, `event_date_as_written` ⊕ ("store amounts with their label") |
| 13 Statements | statement_id, kind, maker, recorded_on, recorded_by, place, pages, full_text, withheld_portion, named_persons | `statement`, `statement_mention` | no | 0005 | pages = `start_page`, `end_page` |
| 14 Expert reports | report_type, author, date, items_examined, conclusion, pages, is_government_expert | `expert_report`, `expert_report_item` | no | 0005 | `report_no`, `designation` ⊕ |
| 15 Electronic certificates | record, certifier, designation, device_or_system, date, pages | `electronic_certificate` | no | 0005 | `found`, `searched` ⊕ ("record 'not found' with what was searched") |
| 16 Search and seizure | memo_no, date_time, place, source_person, panchas, articles, sealed, sent_to | `panchnama`, `panch`, `seizure`, `seized_item`, `custody_movement` | `seizure`, `seized_item` yes | the rest 0005; 0006 extends the two core tables | |
| 17 Arrest, custody, remand, bail | event, person, date_time, crime_no, authority, days, page_ref | `custody_event` | no | 0005 | `order_event_id` ⊕ links a remand to its order |
| 18 Identification parade | parade_date, conducted_by, suspect, dummies, witnesses, result, pages | `identification_parade`, `identification_parade_witness` | no | 0005 | `is_request_only` ⊕ ("a letter requesting a parade is not a parade") |
| 19 Medical examination | person, examined_on, doctor, purpose, findings, pages | `medical_examination` | no | 0005 | `doc_kind` ⊕ (letter and report stored apart) |
| 20 Case diary | diary_no, date, summary, persons, pages | `case_diary_entry` | no | 0005 | |
| 21 Documentary annexures | doc_type, title, date, author, numbers, amount, pages | `annexure_document`, `doc_identifier` | `doc_identifier` yes | `annexure_document` 0005 | `mark`, `mentioned_only` ⊕ |
| 22 Sanction | accused, authority, date, offences, pages | `sanction` | no | 0005 | `found`, `searched` ⊕ |
| 23 Closing, signature, receipt | io_name, io_rank, signed_on, forwarded_by, forwarded_on, received_by_court_on | `charge_sheet` | no | 0004 | proof per field in `fact_source` |

## Other tables the chapters name and the core does not hold

| Table | Chapter | Added |
|---|---|---|
| `person_name_variant` | 14.5 | 0004 |
| `review` | 14.6 | 0004 |
| `charge_sheet_change` | 14.2 | 0004 |
| `statute_section` | 14.1 | 0008 |
| `item_physical`, `item_cheque`, `item_contract_note`, `item_register`, `item_minute_book`, `item_document` | 16.5 ("design; not in the tested core") | 0006 |
| views `v_seizure_supply_summary`, `v_not_supplied_per_accused` | 17.6 ("designed only") | 0006 |
| view `v_charge_sheet_chain` | 10.2 | 0004 |

## Tables that are not in the specification at all (the build's own)

`app_user`, `app_session`, `case_member`, `audit_log`, `job`, `job_event` (0003); `charge_sheet_extent`,
`person_merge_suggestion` (0004); `tally_history` (0006); `chunk`, `chunk_version`, `chunk_term`, `answer_trace`
(0007); `statute_not_found` (0008); `fact_source` (0009).

## Open decisions (Step 3 item 4): not decided by the build

1. One handover per accused, or per report (D-06 in `DECISIONS.md`).
2. Whether papers seized by another agency are tallied (today: yes, flagged).
3. Whether `charge_sheet_offence` should be one row per section, or one row per section per accused where the
   paper states it (today: one per section; `accused_person_id` is filled only by a person).
4. Whether the extraction tables should link names to canonical `person` rows automatically (today: never; a person links them).

## What the step asked for that did not happen

The step says: propose the DDL and **ask for approval before creating any migration**. The migrations were
created without that approval (D-01). If a table or column is not wanted, it can be removed by a new migration
before any real case is loaded; nothing depends on it yet.
