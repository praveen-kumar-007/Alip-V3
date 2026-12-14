-- ALIP v3: one paper, many copies (decision D-56, the user's instruction of 12 December 2026): "the copies of the written
-- complain stay as copies, while in the master ... only one complaint is there", the same rule as for the accused and the
-- witnesses. A paper filed again with a later charge sheet (or twice in one) is linked to the first as its COPY: nothing is
-- deleted or moved, every copy keeps its label, file and pages. The status board says COPY_ONLY / NOT_REPEATED from it
-- (pipeline/s9e_paper_copies.py), and the merged tables gain a part 'paper': each paper once, with every copy and its page.
SET search_path = alip, public;

CREATE TABLE paper_copy (
  span_id          int PRIMARY KEY REFERENCES segment_span ON DELETE CASCADE,
  original_span_id int NOT NULL REFERENCES segment_span ON DELETE CASCADE,
  likeness         numeric(4,3) NOT NULL CHECK (likeness BETWEEN 0 AND 1),
  how              text NOT NULL,                        -- why it is a copy, in plain words
  suggested_by     text NOT NULL DEFAULT 'rule:paper_copies',
  confirmed_by     text, confirmed_at timestamptz,       -- a PERSON who linked or confirmed it; never a machine
  created_at       timestamptz NOT NULL DEFAULT now(),
  CHECK (span_id <> original_span_id)
);
CREATE INDEX ON paper_copy (original_span_id);
COMMENT ON TABLE paper_copy IS 'D-56: a paper filed again (with a later charge sheet, or twice) is a copy of the first; nothing is deleted';

INSERT INTO issue_kind_policy (kind, needs_person, why) VALUES
  ('paper_maybe_copy', true, 'a paper comes close to another one but not enough to call it a copy')
ON CONFLICT (kind) DO NOTHING;

CREATE OR REPLACE VIEW v_master_row AS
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
  UNION ALL
  -- D-56: each paper of a charge sheet once; a copy filed again with another charge sheet joins the line of its original
  SELECT 'paper', b.case_id, s.charge_sheet_id, s.id, 'paper:' || coalesce(pc.original_span_id, s.id), NULL::int,
         sc.name || coalesce(': ' || nullif(left(regexp_replace(coalesce(o.evidence_text, s.evidence_text, ''), '\s+', ' ', 'g'), 140), ''), ''),
         left(s.evidence_text, 200), NULL::text, s.book_id, s.start_page, coalesce(s.evidence_text, sc.name), s.confirmed_by,
         jsonb_build_object('code', s.code, 'kind', sc.name, 'start_page', s.start_page, 'end_page', s.end_page, 'pages', s.end_page - s.start_page + 1,
                            'copy', CASE WHEN pc.span_id IS NULL THEN 'original' ELSE 'copy' END, 'likeness', pc.likeness, 'how', pc.how)
  FROM segment_span s JOIN book b ON b.id = s.book_id JOIN segment_code sc ON sc.code = s.code
  LEFT JOIN paper_copy pc ON pc.span_id = s.id LEFT JOIN segment_span o ON o.id = pc.original_span_id
  WHERE b.kind = 'chargesheet' AND s.parent_span_id IS NULL AND s.charge_sheet_id IS NOT NULL AND s.code LIKE 'M%' AND s.code NOT LIKE 'M33%'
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
COMMENT ON VIEW v_master_row IS 'D-47, D-56: every time a charge sheet names an accused, witness, section, document or seizure, or holds a paper, with its file and page';
