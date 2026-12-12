-- ALIP v3: M33A-M33M are removed (user's instruction of 2 December 2026; D-29).
SET search_path = alip, public;

-- M33 is ONE segment: the police handover of additional documents. The thirteen codes M33A-M33M were never segments;
-- they said what KIND of thing an article or a supplied paper is. That is now a plain word of its own list, shown to
-- people by its name, and no code beginning "M33" other than M33 itself exists any more.
CREATE TABLE thing_kind (
  kind        text PRIMARY KEY,
  name        text NOT NULL,
  is_physical boolean NOT NULL DEFAULT false,      -- an object: matched on label, make, capacity, serial; never opened
  sort_no     int NOT NULL
);
INSERT INTO thing_kind (kind, name, is_physical, sort_no) VALUES
  ('object',          'Physical object (CD, pen drive, floppy, hard disk, mobile, computer)', true,  1),
  ('vehicle',         'Vehicle or other physical object',                                    true,  2),
  ('cheque',          'Cheque',                                                              false, 3),
  ('contract_note',   'Contract note',                                                       false, 4),
  ('register',        'Register',                                                            false, 5),
  ('minute_book',     'Minute book',                                                         false, 6),
  ('resolution',      'Resolution',                                                          false, 7),
  ('bank_statement',  'Bank account statement',                                              false, 8),
  ('letter',          'Letter or email',                                                     false, 9),
  ('photograph',      'Photograph',                                                          false, 10),
  ('certificate_65b', 'Certificate for electronic record',                                   false, 11),
  ('other',           'Other document',                                                      false, 12),
  ('covering_letter', 'Covering letter or receipt',                                          false, 13);

-- the two columns that held an M33 letter code: drop the old rules (whatever PostgreSQL named them), translate, re-tie
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT c.conrelid::regclass::text AS tbl, c.conname FROM pg_constraint c
           WHERE c.conrelid IN ('alip.seized_item'::regclass, 'alip.handover_item'::regclass)
             AND ((c.contype = 'c' AND pg_get_constraintdef(c.oid) LIKE '%M33%')
               OR (c.contype = 'f' AND c.confrelid = 'alip.segment_code'::regclass))
  LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tbl, r.conname);
  END LOOP;
END $$;

CREATE FUNCTION pg_temp.kind_word(code text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE code WHEN 'M33A' THEN 'object' WHEN 'M33B' THEN 'vehicle' WHEN 'M33C' THEN 'cheque' WHEN 'M33D' THEN 'contract_note'
                   WHEN 'M33E' THEN 'register' WHEN 'M33F' THEN 'minute_book' WHEN 'M33G' THEN 'resolution' WHEN 'M33H' THEN 'bank_statement'
                   WHEN 'M33I' THEN 'letter' WHEN 'M33J' THEN 'photograph' WHEN 'M33K' THEN 'certificate_65b' WHEN 'M33M' THEN 'covering_letter'
                   WHEN 'M33L' THEN 'other' ELSE code END $$;
UPDATE seized_item   SET item_kind = pg_temp.kind_word(item_kind) WHERE item_kind LIKE 'M33_';
UPDATE handover_item SET item_kind = pg_temp.kind_word(item_kind) WHERE item_kind LIKE 'M33_';
ALTER TABLE seized_item   ADD CONSTRAINT seized_item_kind_fkey   FOREIGN KEY (item_kind) REFERENCES thing_kind;
ALTER TABLE handover_item ADD CONSTRAINT handover_item_kind_fkey FOREIGN KEY (item_kind) REFERENCES thing_kind;

-- a page of an additional-documents file that was labelled with a letter code is a page of the handover: M33
UPDATE segment_span SET note = concat_ws('; ', note, 'kind read from the page: ' || pg_temp.kind_word(code)), code = 'M33'
WHERE code ~ '^M33[A-M]$';
DELETE FROM segment_code WHERE code ~ '^M33[A-M]$';
