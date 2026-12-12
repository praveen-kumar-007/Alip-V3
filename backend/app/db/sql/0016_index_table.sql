-- ALIP v3: an index drawn as a table (user's instruction of 1 December 2026: "there is an index of the list of
-- documents that should be extracted and shown separately").
-- The first real charge sheet opens with an index of 209 papers in five columns: serial, description of paper, date,
-- page (from - to) and number of pages. The core row keeps serial, particulars and one printed page. The three
-- columns below hold the rest, exactly as written. Nothing here is computed: pages_stated is the paper's own column.
SET search_path = alip, public;

ALTER TABLE document_index_item
  ADD COLUMN printed_page_to int,            -- the last page of the range written in the index ("16 to 45" -> 45)
  ADD COLUMN pages_stated int,               -- the "Nos." column: how many pages the index says the paper has
  ADD COLUMN doc_date_as_written text;       -- the date column, as written ("28.4.2002", "11.5.02")
