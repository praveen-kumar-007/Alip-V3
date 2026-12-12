# ALIP v3: how the code is laid out

The design is `docs/spec/ALIP_v3_Architecture.pdf`. This page maps that design onto the files, so that a reader
can find the code for any chapter and check it.

## The idea in five lines

1. A PDF is uploaded and stored untouched (**book**); every file page is a row (**page**).
2. Each page is read twice; the two readings are compared word by word; every number they disagree on becomes an **issue**.
3. Rules propose where each report starts and ends and what each stretch of pages is (**segment span**); a person confirms.
4. From confirmed spans the 23 **parts** are extracted, each value with its page and its exact words; the **seizure list** is read from the charge sheet; supplied papers (in the bundle or uploaded later) become **handover items**.
5. The **tally** matches the two, exact rules first, and the **checks** (zero-row views) prove nothing was skipped.

Four promises hold everywhere and are enforced in the database, not by habit: every fact keeps its proof; nothing
is overwritten; completeness is checkable by counting; a person has the last word.

## Layers

```
React app (frontend/)  --HTTPS-->  nginx (deploy/)  -->  FastAPI (backend/app/api)  -->  services  -->  PostgreSQL 16 + pgvector
                                                              |                                           ^
                                                              +--> job queue (table `job`) <-- worker (backend/app/worker.py) --> pipeline stages
```

| Layer | Folder | Rule of the layer |
|---|---|---|
| Schema | `backend/app/db/sql/*.sql`, run by `backend/alembic/versions/` | SQL-first, forward-only. `0001_core.sql` is Appendix C verbatim |
| Domain | `backend/app/domain/` | Pure functions (digits, identifiers, dates, amounts, sections, original/xerox). No database |
| Pipeline | `backend/app/pipeline/` | One module per stage. Input a `book_id`; output rows only; idempotent; never touches a row a person confirmed; raises an issue instead of guessing |
| Retrieval | `backend/app/rag/` | Three-layer chunks, embeddings, hybrid search (the ALIP v2 design) |
| Services | `backend/app/services/` | A person's actions. Each one is attributed, audited in the same transaction, and lets the database refuse |
| API | `backend/app/api/` | Thin: authenticate, check role and case, call a service or read a view |
| Security core | `backend/app/core/` | Passwords, sessions, audit log, file storage |
| Rules as data | `backend/app/rules/segment_cues.yaml` | Readable and changeable by a lawyer |

## Chapter to code

| Architecture chapter | Code |
|---|---|
| 3 code / span / status | `0001_core.sql` (tables, checks, views), `pipeline/s7_segments.py`, `services/review.py` |
| 4 page layer | `pipeline/s1_ingest.py::detect_page_layer`, view `v_page_offset_runs` |
| 6.2 two OCR engines | `pipeline/ocr/engines.py`, `pipeline/ocr/align.py`, `pipeline/s2_ocr.py`, `pipeline/s3_compare_ocr.py` |
| 6.4 evidence integrity | `core/storage.py`, triggers in `0004_bundle.sql`, `cli.py verify-files` |
| 7.1 module contract | `pipeline/common.py` (docstring), every stage's docstring |
| 8 data flow and the gate rule | `pipeline/runner.py` (`STAGES`, `PHASES`, gate functions) |
| 9.3 index | `pipeline/s4_index.py` |
| 9.4, 10 report boundaries | `pipeline/s5_boundaries.py`, table `charge_sheet_extent` |
| 9.5 duplicates | `pipeline/s6_duplicates.py` |
| 9.6, 11 segments | `pipeline/s7_segments.py`, `rules/segment_cues.yaml` |
| 9.7, 12, 13 the 23 parts | `pipeline/s8_extract.py`, `0005_extraction.sql`, `0009_fact_source.sql` |
| 9.8, 16 seizure list and supplied papers | `pipeline/s9_seizure.py`, `pipeline/s10_handover.py`, `0006_evidence.sql` |
| 14.8, 15 checks and coverage | views `check_*`, `v_coverage_*`; `pipeline/s12_checks.py`; trigger `book_finish_gate` |
| 17 tally and conflicts | `pipeline/s11_tally.py`, `services/evidence.py`, views `v_register_detail`, `v_identifier_conflict_case` |
| 17.7 register for the application | `services/export.py` |
| 18 semantic search | `rag/chunking.py`, `rag/embeddings.py`, `rag/retrieval.py`, `0007_rag.sql` |
| 19 screens and API | `frontend/src/pages/`, `backend/app/api/routes_*.py`, `docs/api/openapi.json` |
| Appendix A law | `0008_law.sql`, `/law/sections` |

## The life of a book

```
upload (request)        store file, hash, page rows, queue job                        services/books.py
phase 1 (worker)        ingest -> ocr -> compare -> page_layer -> index -> boundaries -> duplicates -> segments -> chunks
                        book.state = review                                            pipeline/runner.py
a person                confirms boundaries and spans, sets statuses, resolves issues  services/review.py
phase 2 (on request)    extract -> seizure -> handover -> tally -> chunks              (gate: boundaries confirmed)
a person                confirms / rejects probable matches, decides conflicts         services/evidence.py
finish                  UPDATE book SET state = 'finished'  -- refused by the database while any check shows rows
```

A supplementary book: phase 1 without index and boundaries (spans get M33 codes); after confirmation, phase 2 is
handover -> tally. The tally then runs only for the items still open; a closed item only gains a reference.

## Where each kind of rule lives (chapter 14.7)

| Kind of rule | Mechanism | Example |
|---|---|---|
| About one row | CHECK | a semantic match needs `confirmed_by`; a seized item needs a page |
| About a relation | foreign key | an extracted value must cite a span |
| About uniqueness | UNIQUE | one tally line per seized item; one file hash per case |
| About absence | a view that must return zero rows | `check_pages_without_span` |
| About history | trigger | audit log append-only; OCR text never overwritten; tally changes kept |
| About a moment | trigger | a book cannot become `finished` while its checks show rows |

Code may add a clearer message in front of a rule; it never replaces one. `tests/test_rules.py::test_the_database_refuses`
drives the database directly, around the code, to show the rules hold without it.

## What is deliberately absent

No language model call, no machine-learning classifier, no code that opens the contents of a CD or pen drive,
no cross-case search, no `DUPLICATE` status, no automatic merge of people, conflicts or duplicate pages, no
downgrade migrations. Each is a decision recorded in `CLAUDE.md` or `DECISIONS.md`.
