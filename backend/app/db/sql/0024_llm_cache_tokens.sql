-- ALIP v3: what each model call read from the prompt cache and wrote to it (5 December 2026), so that the cost of a run
-- can be told from the record: input read from the cache is billed at about a tenth, input written to it at about 1.25
-- times. Nothing stored is changed.
SET search_path = alip, public;

ALTER TABLE llm_call
  ADD COLUMN cache_read_tokens int,
  ADD COLUMN cache_write_tokens int;
