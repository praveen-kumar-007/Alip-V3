-- ALIP v3: typed pages (user's decision of 1 December 2026, docs/DECISIONS.md D-19).
-- A page whose words are real, visible text of the PDF itself (no scan image under them) is read from that text
-- alone. It is not sent to the OCR engines and is not compared with them: on the first real file that comparison
-- produced 2,534 "the two readings differ on a number" issues, every one of them an OCR mistake against exact text.
-- The OCR stage sets this flag; has_text_layer (0004) stays as it was and is also true for a scan with an OCR layer.
SET search_path = alip, public;

ALTER TABLE page ADD COLUMN typed_text boolean NOT NULL DEFAULT false;
