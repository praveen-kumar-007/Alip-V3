-- ALIP v3: seizure list, supplied papers and tally extensions (architecture chapters 16 and 17).
-- Additive to the tested core. The core tally rules (one line per seized item, pass 4 needs a person,
-- no DUPLICATE status) are untouched.
SET search_path = alip, public;

-- ---------- seizure list ----------
ALTER TABLE seizure
  ADD COLUMN seized_from_person_id int REFERENCES person,
  ADD COLUMN seized_from_as_written text,
  ADD COLUMN io_name text,
  ADD COLUMN memo_date_as_written text,
  ADD COLUMN source_code text CHECK (source_code IN ('M10','M23','M25')),
  ADD COLUMN book_id int REFERENCES book,
  ADD COLUMN page_ref int,
  ADD COLUMN evidence_text text,
  ADD COLUMN created_by text NOT NULL DEFAULT 'system',
  ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();

ALTER TABLE seized_item
  ADD COLUMN parent_item_id int REFERENCES seized_item,   -- a cheque book is one item whose children are its cheques
  ADD COLUMN book_id int REFERENCES book,
  ADD COLUMN page_ref int,                                -- FILE page the line was read from
  ADD COLUMN copy_kind_evidence text,                     -- the words that decided original / xerox
  ADD COLUMN item_date_as_written text,
  ADD COLUMN amount_as_written text,
  ADD COLUMN is_not_specified boolean NOT NULL DEFAULT false, -- the property cell says 'not specified' / a dash
  ADD COLUMN embedding vector(1024),
  ADD COLUMN created_by text NOT NULL DEFAULT 'system',
  ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
-- Step 15 gate: nothing seized-item-related is stored without a page.
ALTER TABLE seized_item ADD CONSTRAINT seized_item_has_page
  CHECK (book_id IS NOT NULL AND page_ref IS NOT NULL AND span_id IS NOT NULL);
-- Identity rule (5.2): a seized item is identified by memo + item number as written.
CREATE UNIQUE INDEX seized_item_identity ON seized_item (seizure_id, item_no_as_written, coalesce(parent_item_id, 0));

-- ---------- supplied papers ----------
ALTER TABLE handover_event
  ADD COLUMN created_by text NOT NULL DEFAULT 'system',
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN note text;
-- One bundle event per charge-sheet book and one event per supplementary book.
CREATE UNIQUE INDEX one_event_per_book ON handover_event (book_id) WHERE book_id IS NOT NULL;

ALTER TABLE handover_item
  ADD COLUMN parent_item_id int REFERENCES handover_item,
  ADD COLUMN book_id int REFERENCES book,
  ADD COLUMN page_start int, ADD COLUMN page_end int,
  ADD COLUMN copy_kind_evidence text,
  ADD COLUMN item_date date, ADD COLUMN amount numeric(18,2),
  ADD COLUMN embedding vector(1024),
  ADD COLUMN created_by text NOT NULL DEFAULT 'system',
  ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD CONSTRAINT handover_item_pages_ordered CHECK (page_end IS NULL OR page_end >= page_start);
CREATE UNIQUE INDEX handover_item_per_span ON handover_item (span_id) WHERE span_id IS NOT NULL AND parent_item_id IS NULL;

ALTER TABLE doc_identifier
  ADD COLUMN book_id int REFERENCES book, ADD COLUMN page_ref int,
  ADD COLUMN created_by text NOT NULL DEFAULT 'system';
CREATE UNIQUE INDEX doc_identifier_once ON doc_identifier
  (coalesce(seized_item_id,0), coalesce(handover_item_id,0), id_kind, value_norm);

-- Type-specific fields (section 16.5, "design; not in the tested core"). Each row belongs to exactly one side.
-- A CD, pen drive or floppy is a physical object: only what is written ON it is stored. There is no
-- column, table or code path for its contents (section 16.7).
CREATE TABLE item_physical (
  id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  object_type text, label_text text, make text, capacity text, serial_no text,
  seal_or_memo_no text, colour text, condition text,
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL))
);
CREATE TABLE item_cheque (
  id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  cheque_no text, amount numeric(18,2), cheque_date date, bank text, account_no text,
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL))
);
CREATE TABLE item_contract_note (
  id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  note_no text, note_date date, amount numeric(18,2),
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL))
);
CREATE TABLE item_register (
  id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  register_name text, period text, page_count int,
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL))
);
CREATE TABLE item_minute_book (
  id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  meeting_date date, resolution_no text,
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL))
);
CREATE TABLE item_document (
  id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  title text, doc_date date, sender text, reference_no text, account_no text, period text,
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL))
);

-- ---------- tally ----------
ALTER TABLE tally
  ADD COLUMN matched_on text,              -- the human-readable reason, e.g. 'cheque 984100 on both sides'
  ADD COLUMN seized_text text,             -- the two texts shown side by side on the review screen
  ADD COLUMN supplied_text text,
  ADD COLUMN decided_at timestamptz,
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
  ADD CONSTRAINT tally_confirmed_by_a_person CHECK (confirmed_by IS NULL OR confirmed_by !~ '^(system|rule|ml|llm):'),
  -- A semantic hit must always carry its score and the matching text (section 18.3).
  ADD CONSTRAINT tally_pass4_shows_evidence CHECK (pass_no IS DISTINCT FROM 4 OR status = 'REJECTED'
      OR (similarity IS NOT NULL AND supplied_text IS NOT NULL));
CREATE UNIQUE INDEX one_unlisted_per_supplied_item ON tally (handover_item_id) WHERE status = 'UNLISTED';

ALTER TABLE tally_reference
  ADD COLUMN pass_no int CHECK (pass_no BETWEEN 1 AND 4),
  ADD COLUMN similarity numeric(5,2),
  ADD COLUMN matched_on text,
  ADD COLUMN result text CHECK (result IN ('MATCHED','PARTIAL','PROBABLE','REJECTED')),
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();

-- Nothing is overwritten: every change of a tally line is kept, so an earlier position can be reconstructed.
CREATE TABLE tally_history (
  id bigserial PRIMARY KEY,
  tally_id int NOT NULL,
  seized_item_id int, handover_item_id int,
  status text NOT NULL, pass_no int, similarity numeric(5,2), missing_pages text, confirmed_by text,
  changed_by text NOT NULL,
  changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  reason text
);
CREATE FUNCTION tally_keep_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO alip.tally_history (tally_id, seized_item_id, handover_item_id, status, pass_no, similarity,
                                  missing_pages, confirmed_by, changed_by, reason)
  VALUES (OLD.id, OLD.seized_item_id, OLD.handover_item_id, OLD.status, OLD.pass_no, OLD.similarity,
          OLD.missing_pages, OLD.confirmed_by, coalesce(current_setting('alip.actor', true), 'unknown'), TG_OP);
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER tally_keep_history_trg BEFORE UPDATE OR DELETE ON tally FOR EACH ROW EXECUTE FUNCTION tally_keep_history();

-- ---------- conflicts ----------
-- The core keys a decision by (id_kind, value_norm) only, which is right for the one-case sample of the
-- specification but wrong once the database holds several cases: a decision in one case would close the
-- same number in another. v3 therefore scopes a decision to its case and side (docs/DECISIONS.md, D-07).
ALTER TABLE conflict_decision
  ADD COLUMN case_id int NOT NULL REFERENCES court_case,
  ADD COLUMN side text NOT NULL DEFAULT 'seized' CHECK (side IN ('seized','supplied'));
ALTER TABLE conflict_decision DROP CONSTRAINT conflict_decision_id_kind_value_norm_key;
ALTER TABLE conflict_decision ADD CONSTRAINT conflict_decision_once UNIQUE (case_id, side, id_kind, value_norm);
ALTER TABLE conflict_decision ADD CONSTRAINT conflict_decided_by_a_person CHECK (decided_by !~ '^(system|rule|ml|llm):');

-- Case-aware form of the core view v_identifier_conflict (same grading rules, same wording).
CREATE VIEW v_identifier_conflict_case AS
SELECT sz.case_id, d.id_kind, d.value_norm,
  count(DISTINCT si.id) AS articles,
  CASE WHEN count(DISTINCT si.id) FILTER (WHERE si.copy_kind='original')=1
            AND count(DISTINCT si.id) FILTER (WHERE si.copy_kind='xerox')=count(DISTINCT si.id)-1 THEN 'LOW (original + xerox)'
       WHEN count(DISTINCT si.id) FILTER (WHERE si.copy_kind='unknown')>0 THEN 'REVIEW (copy kind not known)'
       ELSE 'HIGH (two originals or two xerox)' END AS severity,
  string_agg(DISTINCT 'Memo '||sz.memo_no||' item '||si.item_no_as_written||' ['||si.copy_kind||'] '
             ||COALESCE('file p. '||si.page_ref,'page not recorded'), '; ') AS where_it_appears,
  max(cd.decision) AS decision_recorded, max(cd.decided_by) AS decided_by, max(cd.note) AS decision_note
FROM doc_identifier d
JOIN seized_item si ON si.id = d.seized_item_id
JOIN seizure sz ON sz.id = si.seizure_id
LEFT JOIN conflict_decision cd ON cd.case_id = sz.case_id AND cd.side = 'seized'
     AND cd.id_kind = d.id_kind AND cd.value_norm = d.value_norm
GROUP BY sz.case_id, d.id_kind, d.value_norm
HAVING count(DISTINCT si.id) > 1;

-- Register with ids, for the screens (the core view v_seizure_supply_register is kept for the lawyer's export).
CREATE VIEW v_register_detail AS
SELECT sz.case_id, sz.id AS seizure_id, sz.memo_no, sz.memo_date, sz.by_other_agency,
       si.id AS seized_item_id, si.item_no_as_written AS item_no, si.item_kind, si.copy_kind AS listed_copy_kind,
       si.description AS written_in_list, si.quantity, si.amount, si.pages_stated,
       si.book_id AS listed_book_id, si.page_ref AS listed_page, si.is_not_specified,
       t.id AS tally_id, t.status AS tally_status, t.pass_no, t.similarity, t.missing_pages, t.confirmed_by,
       t.matched_on, t.seized_text, t.supplied_text,
       COALESCE(CASE t.status WHEN 'MATCHED' THEN 'SUPPLIED' WHEN 'PARTIAL' THEN 'PARTLY SUPPLIED'
                WHEN 'PROBABLE' THEN 'PROBABLE' WHEN 'NOT_SUPPLIED' THEN 'NOT SUPPLIED'
                WHEN 'REJECTED' THEN 'NOT SUPPLIED' END, 'NOT YET TALLIED') AS supply_position,
       CASE WHEN t.id IS NULL THEN 'NOT YET TALLIED'
            WHEN bool_or(e.mode = 'in_chargesheet_bundle') AND bool_or(e.mode <> 'in_chargesheet_bundle') THEN 'IN BOTH PLACES'
            WHEN bool_or(e.mode = 'in_chargesheet_bundle') THEN 'IN CHARGE SHEET BUNDLE'
            WHEN bool_or(e.mode <> 'in_chargesheet_bundle') THEN 'IN SUPPLEMENTARY'
            ELSE 'NOT FOUND YET' END AS where_found,
       COALESCE(jsonb_agg(jsonb_build_object(
            'handover_item_id', hi.id, 'place', CASE WHEN e.mode = 'in_chargesheet_bundle' THEN 'bundle' ELSE 'supplementary' END,
            'book_id', hi.book_id, 'page_start', hi.page_start, 'page_end', hi.page_end, 'pages', hi.pages,
            'copy_kind', hi.copy_kind, 'received_on', b.received_on, 'description', hi.description,
            'pass_no', tr.pass_no, 'similarity', tr.similarity, 'matched_on', tr.matched_on, 'result', tr.result)
            ORDER BY (e.mode <> 'in_chargesheet_bundle'), b.received_on) FILTER (WHERE hi.id IS NOT NULL AND tr.result IS DISTINCT FROM 'REJECTED'), '[]'::jsonb) AS refs
FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id
LEFT JOIN tally t ON t.seized_item_id = si.id
LEFT JOIN tally_reference tr ON tr.tally_id = t.id
LEFT JOIN handover_item hi ON hi.id = tr.handover_item_id
LEFT JOIN handover_event e ON e.id = hi.event_id
LEFT JOIN book b ON b.id = e.book_id
GROUP BY sz.case_id, sz.id, si.id, t.id;

-- Designed-only views of section 17.6, now built.
CREATE VIEW v_seizure_supply_summary AS
SELECT case_id, seizure_id, memo_no, memo_date,
  count(*) AS listed,
  count(*) FILTER (WHERE supply_position = 'SUPPLIED') AS supplied,
  count(*) FILTER (WHERE supply_position = 'PARTLY SUPPLIED') AS partly,
  count(*) FILTER (WHERE supply_position = 'PROBABLE') AS probable,
  count(*) FILTER (WHERE supply_position = 'NOT SUPPLIED') AS not_supplied,
  count(*) FILTER (WHERE supply_position = 'NOT YET TALLIED') AS not_yet_tallied
FROM v_register_detail GROUP BY case_id, seizure_id, memo_no, memo_date;

-- What each accused did not receive: a seized item counts as received by an accused only when a matching
-- reference lies in a handover event addressed to that accused, or in the charge sheet bundle (which goes to all).
-- OPEN DECISION 4 (section 23.4): confirm on real cases whether the police gave different sets to different accused.
CREATE VIEW v_not_supplied_per_accused AS
SELECT sz.case_id, a.id AS accused_person_id, a.canonical_name AS accused, sz.memo_no,
       si.id AS seized_item_id, si.item_no_as_written AS item_no, si.item_kind, si.description
FROM seized_item si
JOIN seizure sz ON sz.id = si.seizure_id
JOIN (SELECT DISTINCT p.id, p.canonical_name, p.case_id FROM person p
      JOIN charge_sheet_accused ca ON ca.person_id = p.id AND ca.superseded_by IS NULL) a ON a.case_id = sz.case_id
WHERE NOT EXISTS (
  SELECT 1 FROM tally t JOIN tally_reference tr ON tr.tally_id = t.id
  JOIN handover_item hi ON hi.id = tr.handover_item_id JOIN handover_event e ON e.id = hi.event_id
  WHERE t.seized_item_id = si.id AND t.status = 'MATCHED' AND tr.result IS DISTINCT FROM 'REJECTED'
    AND (e.mode = 'in_chargesheet_bundle' OR e.to_accused_id IS NULL OR e.to_accused_id = a.id));

-- Same identifier on two or more SUPPLIED articles (the spec's limit in 17.5: the core view reads the seized
-- side only). A separate view, so the tested core view is not changed.
CREATE VIEW v_identifier_conflict_supplied AS
SELECT e.case_id, d.id_kind, d.value_norm,
  count(DISTINCT hi.id) AS articles,
  CASE WHEN count(DISTINCT hi.id) FILTER (WHERE hi.copy_kind='original')=1
            AND count(DISTINCT hi.id) FILTER (WHERE hi.copy_kind='xerox')=count(DISTINCT hi.id)-1 THEN 'LOW (original + xerox)'
       WHEN count(DISTINCT hi.id) FILTER (WHERE hi.copy_kind='unknown')>0 THEN 'REVIEW (copy kind not known)'
       ELSE 'HIGH (two originals or two xerox)' END AS severity,
  string_agg('Book '||hi.book_id||' '||COALESCE(hi.pages,'page not recorded')||' ['||hi.copy_kind||']', '; ' ORDER BY hi.id) AS where_it_appears,
  max(cd.decision) AS decision_recorded, max(cd.decided_by) AS decided_by, max(cd.note) AS decision_note
FROM doc_identifier d
JOIN handover_item hi ON hi.id = d.handover_item_id
JOIN handover_event e ON e.id = hi.event_id
LEFT JOIN conflict_decision cd ON cd.case_id = e.case_id AND cd.side = 'supplied'
     AND cd.id_kind = d.id_kind AND cd.value_norm = d.value_norm
GROUP BY e.case_id, d.id_kind, d.value_norm
HAVING count(DISTINCT hi.id) > 1;

-- Per-case detail of seized-side conflicts, with every article, for the Conflicts screen.
CREATE VIEW v_identifier_conflict_detail AS
SELECT sz.case_id, d.id_kind, d.value_norm, d.value_as_written,
       si.id AS seized_item_id, sz.memo_no, si.item_no_as_written AS item_no, si.copy_kind, si.description,
       si.book_id, si.page_ref
FROM doc_identifier d
JOIN seized_item si ON si.id = d.seized_item_id
JOIN seizure sz ON sz.id = si.seizure_id
WHERE (d.id_kind, d.value_norm) IN (
  SELECT d2.id_kind, d2.value_norm FROM doc_identifier d2
  JOIN seized_item s2 ON s2.id = d2.seized_item_id JOIN seizure z2 ON z2.id = s2.seizure_id
  WHERE z2.case_id = sz.case_id GROUP BY d2.id_kind, d2.value_norm HAVING count(DISTINCT s2.id) > 1);

-- The extended check summary: the ten core checks plus the checks added by v3. Zero everywhere = clean.
CREATE VIEW check_summary_ext AS
SELECT chk, rows_found FROM check_summary WHERE chk <> 'identifier_conflicts_open' UNION ALL
SELECT 'identifier_conflicts_open', count(*) FROM v_identifier_conflict_case WHERE decision_recorded IS NULL UNION ALL
SELECT 'pages_not_confirmed', count(*) FROM check_pages_not_confirmed UNION ALL
SELECT 'fact_page_outside_span', count(*) FROM check_fact_page_outside_span UNION ALL
SELECT 'identifier_conflicts_supplied_open', count(*) FROM v_identifier_conflict_supplied WHERE decision_recorded IS NULL UNION ALL
SELECT 'audit_chain_broken', count(*) FROM check_audit_chain_broken;
