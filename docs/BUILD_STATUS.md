# ALIP v3: build status, step by step

Status at the end of 30 November 2026. This file is the honest account: for each of the 26 steps of
`docs/spec/ALIP_v3_Claude_Code_Prompts.md` it says what is built, how it was verified, and what is **not** done.
Raw outputs are in `docs/evidence/`. How to re-check each claim: `docs/VERIFICATION_GUIDE.md`.

## Read this first

1. **No real charge sheet has been run through v3.** Everything was verified on SYNTHETIC papers typed by the
   test code (`backend/tests/synth.py`), including the run on the server. The pages say they are synthetic.
2. **It is deployed and running** on the Hostinger VPS at `https://187.126.118.17:8300`, as its own system:
   folder `/opt/alip-v3`, compose project `alip-v3`, its own database, volumes, network and port. It shares
   nothing with v1 (`/opt/alip`) or v2 (`/opt/alip-v2`), which were not touched and were checked healthy after
   every deploy. The certificate is self-signed (v3 has no host name yet): the browser warns once.
3. **On the server the real engines ran**, on a synthetic bundle made of page images with no text layer:
   Tesseract 5.3.0 (eng, hin, mar, guj), the second engine (PaddleOCR models through RapidOCR), the bge-m3
   embedding model, and the Claude API (`claude-opus-5-5`). Output: `docs/evidence/vps_smoke_run.txt`.
   That proves they work together. It does **not** measure their accuracy on Indian court scans.
4. **The Claude API is switched ON on the server**, by the user's decision of 30 November 2026 ("use that same
   API that is in v2 so that the tables are filled correctly"). Page text, and page images of hard pages, are
   sent to Anthropic. Everything it returns is a suggestion that must quote the words on the page it cites or it
   is thrown away; a person still confirms. With the switch off the system runs on rules alone.
5. **The specification's companion files were not supplied**: `alip_v3_core.sql`, `seed_segment_codes.sql`,
   `run_tests.sh`, `test_*.sql`, the Pre-ETL checklist (.docx), the Detailed Breakdown, the Ontology and Schema
   paper. The core SQL was taken from Appendix C of the PDF; the seed and the test fixtures were rebuilt from
   chapters 11, 15, 16, 17 and the logs of Appendix D. Each file says so.
6. **The prompts say "one step, then stop and ask".** The user's instruction was to complete the whole project in
   one go. Where a prompt says "ask me before ...", the choice made is in `docs/DECISIONS.md` as **awaiting the
   user's confirmation**.
7. **Two independent reviews found real faults** (4 critical and 9 high in the adversarial review; 5 high in the
   security review). Most were fixed and re-tested; what is still open is listed in `docs/reviews/RESPONSE.md`.
8. **Handed over empty.** After testing, v3's database and file store on the server were emptied: 0 cases, 0 files, one sign-in (`alip1`). A Help screen explains the work, the screens and every term; an administrator can delete a file or a whole case, with everything read from it.
9. **Nothing is committed to git** and nothing was pushed: the user did not ask for a commit. CI has never run.

Legend: **DONE** built and its gate checked as far as it can be without real papers · **PARTIAL** · **NOT DONE**.

## The steps

| Step | What | Status | Verified how | Not done / not verified |
|---|---|---|---|---|
| 0 | Recon of ALIP v2 (read-only) | **PARTIAL** | Two tool calls; `docs/recon/v2_recon.md` | Items 2 to 6 of the step and most of the "Spec says / v2 shows" table are NOT CHECKED |
| 1 | Repository, environment, machine | **DONE** | Structure of chapter 7; `/health` checks the database; ruff, mypy, pytest pass; `docker compose up` works on the server; both machines measured in `docs/ENVIRONMENT.md` | CI not run (not pushed). No Redis: a PostgreSQL queue (D-02). `make up` not run on the build machine (no Docker engine there) |
| 2 | Core schema, E1–E18, T1–T7 | **DONE** | 26 tests at revision 0002 on PostgreSQL 16.15: 25 tables, 17 views, 54 codes (47 M, 7 X), 33 required; T1–T7 equal Appendix D; 18 bad inserts each refused by the named constraint. Confirmed by the adversarial review | The fixtures are rebuilt, not the originals. E1–E18 name checks are substring matches (review M6) |
| 3 | Rest of the schema | **DONE**, approval pending | 73 tables / 33 views at head (`docs/evidence/schema_counts.txt`); `docs/schema_gap.md` | The DDL was not shown to the user for approval first. Not every new table has its own refusing test |
| 4 | Two upload buttons, files, pages | **DONE** | Same file twice refused; supplementary without date or report refused; page rows = page count; stored read-only by hash; hostile names, non-PDF, damaged, oversize and over-large pages refused. Worked through the public address on the server | "Three real PDFs" not used |
| 5 | OCR 1: Tesseract with word positions | **PARTIAL** | Ran on the server on 15 synthetic scanned pages: words, boxes, confidence, version (5.3.0) and language stored; the image build fails if a language is missing | The ten-page comparison with v2 on real pages is **not done**. **Found:** with all four languages loaded, Tesseract misread the serial numbers of an English index table ("1" as "-", "3" as "WwW"). Choosing the language per page is open work |
| 6 | OCR 2 chosen by testing | **NOT DONE** (decision open) | PaddleOCR models through RapidOCR run on the server as engine 2 (the specification's recommended start). `scripts/ocr_benchmark.py` measures CER, digits, time, memory | No test set, no reference text from the user, no measurement, no choice. RapidOCR runs its default models, not the Devanagari one v2 uses |
| 7 | Compare the two readings, issues | **DONE** (logic) | On the server: 340 words aligned, 98 % agree, 6 digit disagreements each with an issue. A different word split ("No.984100" against "No." "984100") is no longer reported as a disagreement (found on the first real run) | The "poor page" threshold (0.80) is unmeasured |
| 8 | Page layer | **DONE** (logic) | File page, printed page and typed part kept apart; the Navsari **shape** reproduced on synthetic rows; on the server the printed numbers of a scan were read and the gap reported | Not checked against the real Navsari 1.pdf |
| 9 | Index and report boundaries | **DONE** (logic) | Index rows kept as written, anomalies raised; each page's index is read from whichever engine's reading shows its rows; boundaries stored with evidence, never confirmed by code | Valsad (6 reports, 6 books) not validated. Summary-only reports are entered by a person |
| 10 | Duplicate pages | **DONE** (logic) | Linked across the books of a case; zero deleted; an exact copy is not extracted twice | Threshold 0.90 unmeasured; near duplicates untested |
| 11 | Segment spans by rules | **PARTIAL** | Cues are data; spans carry rule, evidence page and words; no page is guessed by a rule | About 16 cues are not from the PDF (listed in the cue file's header). Non-English cue lists are empty. Valsad comparison not done. With the model on, unplaced pages get a model suggestion (quote-checked) instead of staying X99 |
| 12 | Statuses, X codes, X99, coverage | **DONE** (logic) | Nothing defaults to MISSING; X02 needs "no words and no ink"; a book cannot be finished while coverage, status or high-severity checks show rows, and cannot be changed while finished (database triggers) | The Valsad counts (192 cells) are not reproduced. The three rule-breaking checklist rows await the user (D-08). Only some stages have a gate of their own (review H2) |
| 13 | Review screens (React) | **PARTIAL** | 16 screens; build, lint, typecheck and 44 unit tests pass; 45 checks against the live demo API; served by the server's nginx (HTTP 200, CSP and HSTS present). `docs/FRONTEND_NOTES.md` | **Never looked at in a browser** by the builder: layout, colours and real clicks are unverified. No screenshots. Several actions were exercised only as refusals |
| 14 | The 23 parts | **PARTIAL** | A table for every part; a row needs span, file page and exact words; rules read what a fixed phrase can find; with the model on, Claude proposes rows and each is quote-checked (on the server: 27 returned, 25 kept, 0 without proof); a person can enter or correct any value, and a corrected span is not read again | Accuracy on real charge sheets is unmeasured. The per-field comparison on three real cases is not done. Persons are not linked automatically. Dates use "first date found" in the rules |
| 15 | Seizure list, identifiers, original/xerox | **PARTIAL** | Items exactly as written with their page; no numbered line dropped silently; original/xerox from wording only; identifiers normalised (35 tests) | Read from M23 only: M10 and M25 land in other tables. `pages_stated`, `by_other_agency` and cheque-book children are filled only by a person. Formats from real Valsad pages not tested. Nagpur comparison not done |
| 16 | Supplementary documents | **DONE** (logic) | A new book each time; M33 spans without a report; no status rows; in-bundle annexures point at the charge sheet's own book; no code opens media contents. Worked on the server | Synthetic set only |
| 17 | The tally | **DONE** (logic) | Four passes; bundle first; one line per item; found in both places = two references, counted once (seen on the server); re-run touches only open items; a number merely mentioned in another kind of paper is a lead, not a match; pass 4 only proposes | bge-m3 runs on the server but recall@5 is unmeasured; the PROBABLE threshold (0.60) is a guess |
| 18 | Identifier conflicts | **DONE** | T7 reproduced; decisions scoped to their case; supplied-side view reports a number only on two articles of one book | Severity is the same for every kind of identifier |
| 19 | Registers and the application for copies | **DONE** | Word and PDF export open (also on the server); every line has its page; the law reference prints `[verify]` | The per-accused view was built before the user answered (D-06) |
| 20 | Law tables | **DONE** | 42 mappings from Appendix A, all unverified; confirmed against the appendix by the adversarial review | From the appendix, not from `alip_lookup_law`. The "verified" flag is set by an administrator, not tied to a lawyer |
| 21 | Whole-case acceptance on real cases | **NOT DONE** | | Needs the real PDFs uploaded to v3. The server is ready for it |
| 22 | Machine learning as a suggester | **PARTIAL, differently** | No classifier was trained. Instead, by the user's decision, the Claude API suggests codes, rows and seizure items, each quote-checked, none confirmed by a machine | No precision / recall per code. The step's "runs locally" rule is overridden by the user's decision |
| 23 | Security, privilege, backup, audit | **PARTIAL** | Roles, sessions, CSRF, lockout, per-case access, append-only hash-chained audit log, immutable originals; the API runs as a database role that cannot touch the audit trigger (checked on the server). Outbound calls listed in `docs/SECURITY.md` | Backup and restore scripts **not run**. Secret scan not run. Self-signed certificate. Root SSH with a password. Retention policy needs the user. Open findings in `docs/reviews/RESPONSE.md` |
| 24 | Deployment on the server | **PARTIAL** | Deployed and running; the synthetic end-to-end run completed there with timings; v1 and v2 unaffected | No host name or real certificate; no firewall rule added; no monitoring or alerts; restore not tested there; acceptance on real cases not run |
| 25 | Migration from v2 | options written | `docs/v2_migration_options.md` | The decision is the user's. Nothing was migrated |

## What must happen before v3 is used on a real case

1. Change the server's root password and the `alip1` password (both were typed into a chat). Give v3 a host name
   and a real certificate.
2. Upload ONE real charge sheet and look at every screen in a browser. Nobody has yet.
3. Run `scripts/ocr_benchmark.py` on real pages with the user's reference text; decide the second engine and the
   Tesseract language setting per page.
4. Measure recall@5 on confirmed pairs; set the PROBABLE threshold.
5. Load Valsad, Navsari and Nagpur; run Step 21; write `docs/acceptance_report.md`; tune nothing to the answer key.
6. Fill the non-English cue lists from real pages; check or delete the cues that are not from the PDF.
7. Fix the backup script (public-key encryption), run it, and run the restore test on the server.
8. Answer the open decisions in `docs/DECISIONS.md` and the open findings in `docs/reviews/RESPONSE.md`.
