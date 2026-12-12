-- ALIP v3: removing a page that does not belong in an uploaded file (user's request of 6 December 2026, D-41).
-- "This page should not be part of the evidence; remove it permanently, as if it was never uploaded."
--
-- A file's identity (hash, page count, storage path) never changes in ordinary use. Removing a stray page is a
-- deliberate act of an administrator: the stored PDF is replaced by the same file without that page, every page
-- after it moves up by one, and the act is written in the audit log (old and new hash, the page removed, the reason).
-- Like a deletion (0014), it runs with the transaction-local flag alip.purge = 'on'; only then does this check stand
-- aside. Case, kind and file name stay immutable even then.
SET search_path = alip, public;

CREATE OR REPLACE FUNCTION book_identity_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.case_id <> OLD.case_id OR NEW.kind <> OLD.kind OR NEW.file_name <> OLD.file_name THEN
    RAISE EXCEPTION 'book %: case, kind and file name are immutable', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  IF current_setting('alip.purge', true) = 'on' THEN RETURN NEW; END IF;
  IF NEW.sha256 <> OLD.sha256 OR NEW.page_count <> OLD.page_count
     OR NEW.storage_path IS DISTINCT FROM OLD.storage_path AND OLD.storage_path IS NOT NULL THEN
    RAISE EXCEPTION 'book %: sha256, page_count, case, kind, file name and storage path are immutable', OLD.id
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$;
