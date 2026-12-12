-- ALIP v3 retrieval index: the SAME three-layer chunk design as ALIP v2 (schema rag, migration 011):
--   L1 document : one row per book                      (parent_id NULL)
--   L2 section  : one row per segment span of the book  (parent = L1)
--   L3 leaf     : one structural unit (numbered paragraph, table row, heading, note ...) (parent = L2)
-- Only leaves carry a vector and keyword postings. Search = BM25 over chunk_term + pgvector cosine,
-- fused with reciprocal rank fusion (k = 60), exact-match boost, then parent expansion.
-- What differs from v2, on purpose: an L2 section is a v3 segment span (so every hit knows its segment
-- code and report), and every leaf cites FILE pages of its book.
SET search_path = alip, public;

CREATE TABLE chunk (
  chunk_id text PRIMARY KEY,                    -- 'c_' + sha256(book|version|level|seq)[:20]
  parent_id text REFERENCES chunk ON DELETE CASCADE,
  case_id int NOT NULL REFERENCES court_case,
  book_id int NOT NULL REFERENCES book,
  ingest_version text NOT NULL,
  level int NOT NULL CHECK (level IN (1,2,3)),
  seq int NOT NULL,
  -- section context (from the span)
  span_id int REFERENCES segment_span ON DELETE SET NULL,
  charge_sheet_id int REFERENCES charge_sheet,
  segment_code text REFERENCES segment_code,
  section_type text,
  -- leaf structure
  unit_type text,                               -- para | table_row | heading | note | signature | unstructured | page_marker | blank_page
  para_no text,
  page_start int, page_end int,                 -- FILE pages
  segments jsonb NOT NULL DEFAULT '[]',         -- [[file_page, char_start, char_end], ...] so leaves tile each page exactly
  text text NOT NULL,                           -- the original text, unchanged
  overlap_text text,                            -- ~15% tail of the previous part of a split unit; never part of text
  header text,                                  -- context header: [case | book | report | code name | p.N]
  index_text text,                              -- header + overlap + text : what is embedded and keyword-indexed
  norm_text text,
  split_group_id text, split_part int, split_total int,
  merged_from jsonb,
  table_header jsonb,
  language text, script text,
  ocr_engine text, ocr_confidence numeric(5,2), ocr_uncertain boolean NOT NULL DEFAULT false,
  sha256 text NOT NULL,
  kw_len int NOT NULL DEFAULT 0,
  meta jsonb NOT NULL DEFAULT '{}',
  embedding vector(1024),
  embedder text,                                -- which embedder produced the vector (never mix two in one search)
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (level = 1 OR parent_id IS NOT NULL),
  CHECK (level <> 3 OR (page_start IS NOT NULL AND page_end >= page_start))
);
CREATE INDEX ix_chunk_book ON chunk (book_id, ingest_version, level, seq);
CREATE INDEX ix_chunk_case ON chunk (case_id, level);
CREATE INDEX ix_chunk_parent ON chunk (parent_id);
CREATE INDEX ix_chunk_embedding ON chunk USING hnsw (embedding vector_cosine_ops);

-- Which ingest version of a book is searched. Re-indexing writes a new version, then flips this pointer.
CREATE TABLE chunk_version (
  book_id int PRIMARY KEY REFERENCES book,
  current_version text NOT NULL,
  leaves int NOT NULL, vectors int NOT NULL, keyword_docs int NOT NULL,
  built_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunk_term (
  case_id int NOT NULL,
  term text NOT NULL,
  chunk_id text NOT NULL REFERENCES chunk ON DELETE CASCADE,
  tf int NOT NULL,
  PRIMARY KEY (case_id, term, chunk_id)
);
CREATE INDEX ix_chunk_term_chunk ON chunk_term (chunk_id);

-- Every question, what was retrieved, what was answered and what the grounding gate removed.
CREATE TABLE answer_trace (
  id bigserial PRIMARY KEY,
  case_id int NOT NULL REFERENCES court_case,
  asked_by text NOT NULL,
  question text NOT NULL,
  mode text NOT NULL,
  retrieved jsonb NOT NULL DEFAULT '[]',
  answer jsonb,
  gate jsonb,
  model text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Zero-loss parity (v2 retrieval/verify.py): for the current version, leaves = vectors = keyword documents.
CREATE VIEW check_chunk_parity AS
SELECT v.book_id, v.current_version,
       (SELECT count(*) FROM chunk c WHERE c.book_id = v.book_id AND c.ingest_version = v.current_version AND c.level = 3) AS leaves,
       (SELECT count(*) FROM chunk c WHERE c.book_id = v.book_id AND c.ingest_version = v.current_version AND c.level = 3
          AND c.embedding IS NOT NULL) AS vectors,
       (SELECT count(DISTINCT t.chunk_id) FROM chunk_term t JOIN chunk c ON c.chunk_id = t.chunk_id
          WHERE c.book_id = v.book_id AND c.ingest_version = v.current_version) AS keyword_docs
FROM chunk_version v
WHERE (SELECT count(*) FROM chunk c WHERE c.book_id = v.book_id AND c.ingest_version = v.current_version AND c.level = 3)
   <> (SELECT count(*) FROM chunk c WHERE c.book_id = v.book_id AND c.ingest_version = v.current_version AND c.level = 3
          AND c.embedding IS NOT NULL);
