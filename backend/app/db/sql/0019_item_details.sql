-- ALIP v3: what a seized item states about itself beyond a cheque number (step 2 of the work agreed on 1 Dec 2026, D-27).
-- {"bank", "bank_key", "period_from", "period_to", "period_as_written", "pages", "pages_as_written"}: only what the
-- line itself writes, read by fixed patterns (app/domain/details.py). A supplied document keeps the same in
-- handover_item.extra_fields -> 'details'.
SET search_path = alip, public;

ALTER TABLE seized_item ADD COLUMN details jsonb NOT NULL DEFAULT '{}';
