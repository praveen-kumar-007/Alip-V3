-- ALIP v3: the MASTER tables of a case (decision D-47, the user's instruction of 10 December 2026): the main charge
-- sheet and every supplementary charge sheet of one FIR merged into one table per part, each person, section, document
-- and seizure ONCE, with the charge sheets that name it, its number in each, and the file and page in each. A case with
-- ONE charge sheet has the same tables with the same fields, filled from that charge sheet.
--
-- These are VIEWS. They store nothing, change nothing and delete nothing: every row of every charge sheet stays as it
-- is, with its page, and the merge is worked out when a table is opened.
--
-- What counts as the same thing (exact rules only; nothing is joined on a guess):
--   accused, witness  the same PERSON (person_id, decided by the stage `people` and by a person on the People screen).
--                     A row without a person stays a line of its own.
--   section           the same act and section; "120[B]", "120 B" and "120(B)" are 120B
--   document          the same kind, title, date, numbers and amount
--   police list       the same description and date in the police's own list of documents
--   seizure           the same memo number and date; a memo without either stays a line of its own
SET search_path = alip, public;

-- the charge sheets of each FIR in their order. `counts`: its papers are in the case and it is a report that can name
-- accused and witnesses (a closure report or a report known only from a summary is listed but not counted)
CREATE VIEW v_master_sheet AS
SELECT x.*, count(*) FILTER (WHERE x.counts) OVER (PARTITION BY x.fir_id) AS sheets_in_fir,
       max(x.ord) FILTER (WHERE x.counts) OVER (PARTITION BY x.fir_id) AS last_ord
FROM (
  SELECT cs.id AS charge_sheet_id, f.case_id, cs.fir_id, f.fir_no, cs.label, cs.report_no, cs.report_type, cs.report_date, cs.supplements_id,
         cs.known_from_summary_only,
         (NOT cs.known_from_summary_only AND cs.report_type NOT IN ('closure_A', 'closure_B', 'closure_C')) AS counts,
         row_number() OVER (PARTITION BY cs.fir_id ORDER BY (cs.report_type <> 'original'), cs.chain_seq, cs.report_date NULLS LAST, cs.id) AS ord
  FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id
) x;
COMMENT ON VIEW v_master_sheet IS 'D-47: the charge sheets of each FIR in order, the main one first';

-- one line for each time a charge sheet names something, with its proof and all its fields as read
CREATE VIEW v_master_row AS
WITH r AS (
  SELECT 'accused'::text AS part, a.case_id, a.charge_sheet_id, a.id AS row_id,
         CASE WHEN a.person_id IS NOT NULL THEN 'person:' || a.person_id ELSE 'row:' || a.id END AS merge_key, a.person_id,
         coalesce(p.canonical_name, a.name) AS name, a.name AS name_as_written, a.no_in_sheet AS no_in_sheet, a.book_id, a.page_ref AS file_page,
         a.value_as_written, a.confirmed_by, to_jsonb(a) AS f
  FROM charge_sheet_accused a LEFT JOIN person p ON p.id = a.person_id WHERE a.superseded_by IS NULL
  UNION ALL
  SELECT 'witness', w.case_id, w.charge_sheet_id, w.id, CASE WHEN w.person_id IS NOT NULL THEN 'person:' || w.person_id ELSE 'row:' || w.id END, w.person_id,
         coalesce(p.canonical_name, w.name), w.name, w.lw_no, w.book_id, w.page_ref, w.value_as_written, w.confirmed_by, to_jsonb(w)
  FROM charge_sheet_witness w LEFT JOIN person p ON p.id = w.person_id WHERE w.superseded_by IS NULL
  UNION ALL
  SELECT 'section', o.case_id, o.charge_sheet_id, o.id, 'section:' || lower(o.act) || ':' || s.sec, NULL::int, o.act || ' ' || s.sec, o.section_as_written,
         NULL::text, o.book_id, o.page_ref, o.value_as_written, o.confirmed_by,
         to_jsonb(o) || jsonb_build_object('section', s.sec, 'accused', p.canonical_name)
  FROM charge_sheet_offence o LEFT JOIN person p ON p.id = o.accused_person_id
  CROSS JOIN LATERAL (SELECT upper(regexp_replace(coalesce(
      -- the words on the page say "120[B]" where the number alone was kept: the letter belongs to the section
      (regexp_match(coalesce(o.section_as_written, '') || ' ' || o.value_as_written, '\m(' || regexp_replace(o.section, '\D.*$', '') || '\s*[\[(]\s*[A-Za-z]\s*[\])])'))[1],
      o.section), '[\s\[\](){}.\-]', '', 'g')) AS sec0) s0
  CROSS JOIN LATERAL (SELECT CASE WHEN o.section ~ '^\d+$' OR o.section ~ '[\[(]' THEN s0.sec0 ELSE upper(regexp_replace(o.section, '\s', '', 'g')) END AS sec) s
  WHERE o.superseded_by IS NULL
  UNION ALL
  SELECT 'document', d.case_id, d.charge_sheet_id, d.id,
         'document:' || md5(concat_ws('|', lower(d.doc_type), lower(regexp_replace(coalesce(d.title, d.value_as_written), '[^[:alnum:]]+', ' ', 'g')), d.doc_date,
                                      regexp_replace(coalesce(d.numbers, ''), '\s', '', 'g'), d.amount, d.mark)),
         NULL, coalesce(d.title, left(d.value_as_written, 200)), d.title, d.mark, d.book_id, d.page_ref, d.value_as_written, d.confirmed_by, to_jsonb(d)
  FROM annexure_document d WHERE d.superseded_by IS NULL
  UNION ALL
  SELECT 'police_list', b.case_id, coalesce(i.charge_sheet_id, e.charge_sheet_id), i.id,
         'list:' || md5(lower(regexp_replace(i.particulars, '[^[:alnum:]]+', ' ', 'g')) || '|' || coalesce(i.doc_date_as_written, '')),
         NULL, i.particulars, i.particulars, i.serial_no, i.book_id, coalesce(i.index_file_page, i.file_page), coalesce(i.row_text, i.particulars), i.confirmed_by, to_jsonb(i)
  FROM document_index_item i JOIN book b ON b.id = i.book_id
  LEFT JOIN LATERAL (SELECT x.charge_sheet_id FROM charge_sheet_extent x WHERE x.book_id = i.book_id
                       AND coalesce(i.index_file_page, i.file_page, 1) BETWEEN x.start_page AND x.end_page ORDER BY x.start_page DESC LIMIT 1) e ON true
  UNION ALL
  SELECT 'seizure', z.case_id, cz.charge_sheet_id, z.id,
         CASE WHEN z.memo_date IS NOT NULL AND coalesce(z.memo_no, '') <> '' THEN 'memo:' || lower(regexp_replace(z.memo_no, '\s', '', 'g')) || '|' || z.memo_date ELSE 'row:' || z.id END,
         NULL, 'Memo ' || z.memo_no || coalesce(' of ' || coalesce(z.memo_date_as_written, to_char(z.memo_date, 'DD-MM-YYYY')), ''), z.memo_no, z.memo_no, z.book_id, z.page_ref,
         coalesce(z.evidence_text, 'Memo ' || z.memo_no), z.confirmed_by,
         to_jsonb(z) || jsonb_build_object('relation', cz.relation, 'seized_from', coalesce(p.canonical_name, z.seized_from_as_written),
                                           'articles', (SELECT count(*) FROM seized_item si WHERE si.seizure_id = z.id AND NOT si.is_not_specified))
  FROM seizure z JOIN charge_sheet_seizure cz ON cz.seizure_id = z.id LEFT JOIN person p ON p.id = z.seized_from_person_id
)
SELECT r.part, r.case_id, sh.fir_id, r.merge_key, r.person_id, r.name, r.name_as_written, r.no_in_sheet, r.charge_sheet_id, sh.label AS sheet_label, sh.report_no,
       sh.report_type, sh.report_date, sh.ord, r.row_id, r.book_id, b.file_name, r.file_page, pg.printed_page::text AS printed_page, r.value_as_written, r.confirmed_by,
       -- the fields of the part alone: housekeeping and empty values left out
       (SELECT coalesce(jsonb_object_agg(k, v), '{}'::jsonb) FROM jsonb_each(r.f - ARRAY['id', 'case_id', 'charge_sheet_id', 'person_id', 'span_id', 'book_id', 'page_ref', 'region',
            'value_as_written', 'value_normalised', 'confidence', 'created_by', 'created_at', 'confirmed_by', 'confirmed_at', 'superseded_by', 'embedding', 'accused_person_id',
            'index_file_page', 'printed_page_raw', 'resolved_by', 'suggested_by', 'row_text', 'found_book_id', 'seized_from_person_id', 'source_code', 'evidence_text',
            'number_source']) AS j(k, v)
        WHERE v <> 'null'::jsonb AND v <> '""'::jsonb) AS fields
FROM r JOIN v_master_sheet sh ON sh.charge_sheet_id = r.charge_sheet_id LEFT JOIN book b ON b.id = r.book_id
LEFT JOIN page pg ON pg.book_id = r.book_id AND pg.file_page = r.file_page;
COMMENT ON VIEW v_master_row IS 'D-47: every time a charge sheet names an accused, witness, section, document or seizure, with its file and page';

-- the merged table: one line per person / section / document / seizure of an FIR
CREATE VIEW v_master_table AS
SELECT m.part, m.case_id, m.fir_id, m.merge_key, m.person_id, m.name, m.named_in, s.sheets_in_fir, m.first_ord, m.last_ord,
       (m.named_in > 0 AND m.first_ord > 1) AS new_in_later_sheet,
       fl.fields, fl.differing_fields, m.appearances
FROM (
  SELECT r.part, r.case_id, r.fir_id, r.merge_key, max(r.person_id) AS person_id, (array_agg(r.name ORDER BY r.ord DESC, r.row_id))[1] AS name,
         count(DISTINCT r.charge_sheet_id) AS named_in, min(r.ord) AS first_ord, max(r.ord) AS last_ord,
         jsonb_agg(jsonb_build_object('charge_sheet_id', r.charge_sheet_id, 'label', r.sheet_label, 'report_no', r.report_no, 'report_type', r.report_type,
                                      'report_date', r.report_date, 'ord', r.ord, 'no_in_sheet', r.no_in_sheet, 'name_as_written', r.name_as_written,
                                      'row_id', r.row_id, 'book_id', r.book_id, 'file_name', r.file_name, 'page', r.file_page, 'printed_page', r.printed_page,
                                      'value_as_written', r.value_as_written, 'confirmed_by', r.confirmed_by, 'fields', r.fields)
                   ORDER BY r.ord, r.file_page, r.row_id) AS appearances
  FROM v_master_row r GROUP BY r.part, r.case_id, r.fir_id, r.merge_key
) m
JOIN LATERAL (SELECT max(sh.sheets_in_fir) AS sheets_in_fir FROM v_master_sheet sh WHERE sh.fir_id = m.fir_id) s ON true
CROSS JOIN LATERAL (
  -- each field as the LATEST charge sheet that states it gives it; a field whose value is not the same in every charge sheet is named
  SELECT coalesce(jsonb_object_agg(q.k, q.v), '{}'::jsonb) AS fields, coalesce(array_agg(q.k ORDER BY q.k) FILTER (WHERE q.n > 1), '{}') AS differing_fields
  FROM (SELECT e.k, (array_agg(e.v ORDER BY (a.x ->> 'ord')::int DESC, a.n))[1] AS v, count(DISTINCT lower(e.v #>> '{}')) AS n
        FROM jsonb_array_elements(m.appearances) WITH ORDINALITY AS a(x, n) CROSS JOIN LATERAL jsonb_each(a.x -> 'fields') AS e(k, v) GROUP BY e.k) q
) fl;
COMMENT ON VIEW v_master_table IS 'D-47: main and supplementary charge sheets merged: each accused, witness, section, document and seizure of an FIR once, with the charge sheets that name it';

-- the two tables of persons with their fields as columns, for reading with SQL
CREATE VIEW v_master_accused AS
SELECT t.case_id, f.fir_no, t.name, t.named_in, t.sheets_in_fir, t.fields ->> 'list' AS position_now, t.fields ->> 'alias' AS alias, t.fields ->> 'relative' AS relative,
       t.fields ->> 'age' AS age, t.fields ->> 'occupation' AS occupation, t.fields ->> 'address' AS address, t.fields ->> 'arrest_dt' AS arrest_dt,
       t.fields ->> 'custody_status' AS custody_status, t.fields ->> 'remand_dates' AS remand_dates, t.fields ->> 'bail_details' AS bail_details,
       t.fields ->> 'sections' AS sections, t.fields ->> 'reason' AS reason,
       (SELECT string_agg(concat_ws(' ', a.x ->> 'label', 'no. ' || (a.x ->> 'no_in_sheet'), '(' || (a.x ->> 'file_name') || ', p. ' || (a.x ->> 'page') || ')'), '; ' ORDER BY a.n)
        FROM jsonb_array_elements(t.appearances) WITH ORDINALITY a(x, n)) AS charge_sheets_and_pages, t.person_id, t.fir_id, t.merge_key
FROM v_master_table t JOIN fir f ON f.id = t.fir_id WHERE t.part = 'accused';

CREATE VIEW v_master_witness AS
SELECT t.case_id, f.fir_no, t.name, t.named_in, t.sheets_in_fir, t.fields ->> 'role' AS role, t.fields ->> 'address_or_post' AS address_or_post,
       t.fields ->> 'subject' AS subject, t.fields ->> 'pw_no' AS pw_no, t.fields ->> 'statement_ref' AS statement_ref,
       (SELECT string_agg(concat_ws(' ', a.x ->> 'label', 'no. ' || (a.x ->> 'no_in_sheet'), '(' || (a.x ->> 'file_name') || ', p. ' || (a.x ->> 'page') || ')'), '; ' ORDER BY a.n)
        FROM jsonb_array_elements(t.appearances) WITH ORDINALITY a(x, n)) AS charge_sheets_and_pages, t.person_id, t.fir_id, t.merge_key
FROM v_master_table t JOIN fir f ON f.id = t.fir_id WHERE t.part = 'witness';
