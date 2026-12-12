-- ALIP v3: a search panchnama that lists the articles seized is a source of the seizure list too (D-25).
-- The core allowed a seizure to be read from M10, M23 or M25 only. On the first real file four memos open on a page
-- that is a search panchnama (for example "Office Search Panchnama ( 11 )", 23 articles) and could not be stored.
SET search_path = alip, public;

DO $$
DECLARE c text;
BEGIN
  SELECT conname INTO c FROM pg_constraint
   WHERE conrelid = 'alip.seizure'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%source_code%';
  IF c IS NOT NULL THEN
    EXECUTE format('ALTER TABLE alip.seizure DROP CONSTRAINT %I', c);
  END IF;
END $$;

ALTER TABLE seizure ADD CONSTRAINT seizure_source_code_check CHECK (source_code IN ('M10', 'M22', 'M23', 'M25'));
