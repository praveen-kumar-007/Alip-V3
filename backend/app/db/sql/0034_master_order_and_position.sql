-- ALIP v3: two corrections of the merged tables (decision D-48, 10 December 2026), from the user's own schema paper "ALIP
-- Schema for an FIR with Multiple Charge Sheets" (25 November 2026). Views only: no row is touched.
--   1. The charge sheets of an FIR stand in the order of their DATES, the main one first, whatever the order in which
--      their files were uploaded.
--   2. The final position of an accused (section 7.2 of that paper): a person sent up in ANY charge sheet is charge-sheeted,
--      also when a later charge sheet names them again under "not sent up" because they were charged earlier.
SET search_path = alip, public;

CREATE OR REPLACE VIEW v_master_sheet AS
SELECT x.*, count(*) FILTER (WHERE x.counts) OVER (PARTITION BY x.fir_id) AS sheets_in_fir,
       max(x.ord) FILTER (WHERE x.counts) OVER (PARTITION BY x.fir_id) AS last_ord
FROM (
  SELECT cs.id AS charge_sheet_id, f.case_id, cs.fir_id, f.fir_no, cs.label, cs.report_no, cs.report_type, cs.report_date, cs.supplements_id,
         cs.known_from_summary_only,
         (NOT cs.known_from_summary_only AND cs.report_type NOT IN ('closure_A', 'closure_B', 'closure_C')) AS counts,
         row_number() OVER (PARTITION BY cs.fir_id ORDER BY (cs.supplements_id IS NOT NULL OR cs.report_type <> 'original'), cs.report_date NULLS LAST, cs.chain_seq, cs.id) AS ord
  FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id
) x;

CREATE OR REPLACE VIEW v_master_accused AS
SELECT t.case_id, f.fir_no, t.name, t.named_in, t.sheets_in_fir,
       CASE WHEN jsonb_path_exists(t.appearances, '$[*].fields ? (@.list == "SENT_UP")') THEN 'CHARGE_SHEETED' ELSE 'NOT_SENT_UP' END AS position_now,
       t.fields ->> 'alias' AS alias, t.fields ->> 'relative' AS relative,
       t.fields ->> 'age' AS age, t.fields ->> 'occupation' AS occupation, t.fields ->> 'address' AS address, t.fields ->> 'arrest_dt' AS arrest_dt,
       t.fields ->> 'custody_status' AS custody_status, t.fields ->> 'remand_dates' AS remand_dates, t.fields ->> 'bail_details' AS bail_details,
       t.fields ->> 'sections' AS sections, t.fields ->> 'reason' AS reason,
       (SELECT string_agg(concat_ws(' ', a.x ->> 'label', 'no. ' || (a.x ->> 'no_in_sheet'), '(' || (a.x ->> 'file_name') || ', p. ' || (a.x ->> 'page') || ')'), '; ' ORDER BY a.n)
        FROM jsonb_array_elements(t.appearances) WITH ORDINALITY a(x, n)) AS charge_sheets_and_pages, t.person_id, t.fir_id, t.merge_key
FROM v_master_table t JOIN fir f ON f.id = t.fir_id WHERE t.part = 'accused';
