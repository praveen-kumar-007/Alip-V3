# Response to the two independent reviews

Two agents that took no part in the build reviewed it on 30 November 2026:

* `adversarial_review.md`: told to work against the builder and find what is wrong, overclaimed or untested. 4 critical, 9 high, 13 medium, 10 low.
* `security_review.md`: 0 critical, 5 high (one more fixed while it was reviewing), 13 medium, 14 low, 6 info.

This file says what was done about each finding. **Fixed** means changed in code and covered by the test or the
server check named. **Open** means not changed; the reason is given. Nothing is marked fixed that was not run.
After the fixes: `134 passed`, ruff clean, mypy clean (`docs/evidence/`), and the deployed system re-checked
(`docs/evidence/vps_smoke_run.txt`).

## Adversarial review

| # | Finding | Status | What was done |
|---|---|---|---|
| C1 | A supplied bank letter that mentions a cheque number made the seized cheque SUPPLIED | **Fixed** | Pass 1 gives MATCHED only when the supplied paper is of the same kind as the seized item. A number found in a paper of another kind is a PROBABLE lead for a person. `test_a_letter_that_only_MENTIONS_the_cheque_number_is_not_the_cheque` |
| C2 | Pass 2 paired cheque 111111 with cheque 222222 (same day and amount) | **Fixed** | Two papers that each carry a number of the same sort, with different numbers, never match on pass 2. `test_two_cheques_of_one_day_and_amount_with_different_numbers_do_not_match` |
| C3 | Seized items dropped silently (repeated numbers, upper-case continuation lines, lines before the "seized" line) | **Fixed** | Every numbered line of a memo is now either an item or listed in a high-severity issue with its page and words; a repeated item number stores both lines and raises an issue; continuation lines are joined whatever their case. Migration 0011 drops the index that caused the silent skip. `test_no_numbered_line_of_a_memo_is_dropped_silently` |
| C4 | Re-running phase 2 put the machine's value back beside a person's correction and duplicated confirmed rows | **Fixed** | A span that holds any row a person confirmed, entered or corrected is not read again, by the rules or by the model. Tested inside `test_the_whole_story` (correct a value, confirm another, re-run, counts unchanged) |
| H1 | A book could be finished with statuses unconfirmed, contradictions and open high issues | **Fixed** | Migration 0011: the finish trigger also requires no status contradiction, every status confirmed by a person, and no open high-severity issue of the book |
| H2 | The gate rule is real for two stages only | **Partly** | Added: a finished book is not processed again. Still true: five rule stages have no gate of their own, and `compare` runs when a page has one reading (it raises the issue instead of stopping). `BUILD_STATUS.md` now says exactly this |
| H3 | Identifier normalisation errors (number swallowing a date, `sr` inside a word, `Nos.`, padded `G.P. 068/03`) | **Fixed** | `domain/identifiers.py`; five new tests in `test_domain.py` |
| H4 | "420 IPC and 66 IT Act" stored as IPC 66; dates and "jobs and" misread | **Fixed** | An Act word must stand alone; a line is read Act-first or Act-after as its first Act shows; an unknown "X Act" files its sections under Other; dates are removed first. `test_sections_go_to_their_own_act` |
| H5 | "registers 2001-02" read as Rs 2001 | **Fixed** | The currency word must stand alone. Test in `test_domain.py` |
| H6 | An exact duplicate page extracted as a second statement | **Fixed** | A span whose every page is an exact repeat of an earlier page is not extracted (it keeps its span and its link). Tested in `test_the_whole_story` |
| H7 | Rejecting one proposal reset a line a person had confirmed | **Fixed** | `services/evidence.py::reject_match` leaves a confirmed line alone when another proposal is turned down |
| H8 | Index continuation page with fewer than four rows dropped; last index row's span ran to the end of the report | **Fixed** | A continuing index page needs one row; the last row's span is its first page only (the end is not written, so it is not guessed) |
| H9 | Heartbeat only between stages; a long OCR stage would be run twice | **Fixed** | A heartbeat thread beats every 30 s while a job runs. Not tested with two workers |
| M1 | "not stated" written where the code simply did not read | **Fixed** | Such fields now hold `[not read by the rule: enter from the page]`; "not stated" is kept for where the paper itself is silent |
| M2 | "panchnama not signed" gave memo number `t`; placeholder numbers in as-written columns | **Partly** | The memo-number pattern now needs the whole word "No" and a digit. The placeholders `[not stated] book N p. M` are still written into `memo_no` / `fir_no` (the columns are NOT NULL in the core) with an issue raised |
| M3 | First date found is taken as the report / FIR / forwarding date; "original" anywhere in a supplied paper | **Open** | These are suggestions a person confirms, and the model-assisted extraction now reads the same fields with a quote. The heuristics themselves are unchanged |
| M4 | About 16 cues not in the PDF although the header said none were added | **Fixed (the statement)** | The header of `segment_cues.yaml` now lists them and says they are not backed by a page. The cues themselves remain, to be checked on real pages or deleted |
| M5 | Seizure list read from M23 only; several columns never written | **Open** | True. M10 is read into `charge_sheet_property` and M25 into `custody_movement`, not into `seized_item`; `pages_stated`, `by_other_agency`, cheque-book children and `charge_sheet_change` are filled only by a person. Stated in `BUILD_STATUS.md` step 15 |
| M6 | Weak tests (a branch that never runs, substring name checks, untested paths) | **Partly** | New tests for C1, C2, C3, C4, H3–H6. Still untested: near duplicates, job retries, PARTIAL through the service, a refusing test for every one of the new tables |
| M7 | Documents described reviews and files before they existed | **Fixed** | The files now exist; the three wrong file names were corrected |
| M8 | nginx `add_header` in a location cancelled the inherited security headers | **Fixed** | Headers moved to `deploy/alip-headers.conf`, included in every location that sets a header. Checked on the server: CSP and HSTS present on the app shell |
| M9 | A MISFILED status could name a report of another case | **Fixed** | Refused with 422 |
| M10 | A scanner's hidden text layer treated as the first reading at confidence 100 | **Open** | Risk noted. On the server the first real scan had no text layer and both OCR engines ran. Mitigation to build: compare the text layer with an OCR reading and distrust it when they differ widely |
| M11 | Rejections not remembered; no way to re-run stages 5 to 7 after adding a report by hand | **Open** | A rejected rule span can be suggested again on a re-run of stage 7 |
| M12 | Consecutive supplementary pages of one kind become one supplied item | **Open** | By design a suggestion: the person splits it on the Spans screen. Worth a clearer prompt in the UI |
| M13 | A top line "2002" read as printed page 2002 | **Fixed** | A bare four-digit year is left unread |
| L1–L5, L8 | Various | **Open** | Recorded; none changes a stored fact silently |
| L6 | A photo or handwritten page with no words suggested as blank | **Fixed** | Blank now needs "no words" and "almost no ink" (`page.ink_ratio`, migration 0011) |
| L7 | Generalised names of M11, M12, M15 not stated | **Fixed** | Stated in `DECISIONS.md` (open decision 9) |
| L9 | Failed-job events logged under the wrong stage | **Fixed** | |
| L10 | Deployment files never run | **Fixed by running them** | The stack was built and run on the server (below). `.dockerignore` added; model files fetched at image build; `!override` works with the server's Compose v5.6 |

## Security review

| # | Finding | Status | What was done |
|---|---|---|---|
| H1 | Request bodies read before sign-in, up to 705 MB on every route | **Fixed** | nginx: 256 KB for every route, 705 MB only on the two upload routes. API: any non-upload body over 256 KB is refused; an upload from a caller without a valid session is refused before the body is read. Server check: an anonymous 5 MB request answers 413 |
| H2 | The app's database role was owner and superuser; the audit trigger could be disabled and the chain recomputed | **Fixed** | The API and worker connect as `alip_app`, which owns nothing. Server check: `ALTER TABLE ... DISABLE TRIGGER`, `UPDATE` and `DELETE` on `audit_log`, and `DROP TABLE` are all refused. **Still open:** the chain is not anchored off the server, so someone with the OWNER password or root on the server could rewrite it |
| H3 | nginx header inheritance | **Fixed** | See adversarial M8 |
| H4 | `supplements_id` and `*_id` fields in a body accepted from another case | **Fixed** | Both are checked against the case; an unknown `*_id` field is refused |
| H5 | A finished book could be changed without reopening | **Fixed** | Migration 0013: spans, boundaries and statuses of a finished book cannot be inserted, changed or deleted |
| H6 | Regexes taking seconds on a crafted line | **Fixed for the cases found** | `lines_of` cuts a run of blanks to three and a line to 1,000 characters before any pattern runs; the chunker skips its patterns on lines over 2,000 characters. The reviewer's sweep did not finish for five files, so this is not proven complete; there is still no per-stage time limit |
| M1 | No page-dimension limit (a 522-byte PDF that renders to 10.8 GB) | **Fixed** | Upload refused when a page would exceed 80 megapixels at the render DPI |
| M3 | Five wrong passwords lock any account; the lock message revealed the account | **Partly** | The message is now the same as any refusal. The lockout itself can still be used to lock an account out for 15 minutes; with one administrator that matters. A second factor or an IP allow-list is the real answer |
| M4 | Audit hash depended on the session time zone; fields joined with a bare `|`; anonymous callers chose `actor` | **Fixed** | Migration 0013: time hashed as microseconds since 1970, fields length-prefixed; failed sign-ins are recorded with actor `anonymous` |
| M5 | Evidence could be changed at database level in ways the triggers did not cover | **Partly** | Deleting an OCR reading is now refused. `words_json` updates, some `book` columns and the `confirmed_by` prefix check (case-sensitive) are unchanged. Not reachable through the API; the app role still has UPDATE on those tables |
| M6 | The "internal" network is not internal; model files unpinned | **Open** | The API must reach the Claude API now, so the network cannot be closed. An egress rule allowing only `api.anthropic.com` is the fix to build |
| M7 | SQL parameters could reach logs; tracebacks returned to readers | **Fixed** | `hide_parameters=True`; job events carry the error line only, the traceback stays in the server log |
| M8 | Backup: symmetric passphrase on the server, unauthenticated CBC, plaintext in /tmp | **Open** | `deploy/backup.sh` is unchanged and has **not been run**. Use public-key encryption (age / gpg) before relying on it |
| M9 | Without the prod overlay the stack ran in dev mode | **Fixed** | The compose file defaults to `prod` |
| M10 | The whole `.env` goes to every back-end container | **Open** | `.dockerignore` added. Per-service secrets not done |
| M11 | No disk quota; `.part` files never swept | **Open** | |
| M12 | Page text and images go to the Claude API when switched on; documents still said "none" | **Fixed (documents) / by the user's decision** | The user decided on 30 November 2026 to use the Claude API. `SECURITY.md` and `DECISIONS.md` now say so. A daily call ceiling was added (`ALIP_LLM_MAX_CALLS_PER_DAY`). **Still true:** on a page only the model could read, the quote gate checks the model against its own transcription; those rows are marked by their source and need a person |
| M13 | Self-signed certificate on a public port | **Open** | True of the test deployment. A host name and a real certificate are needed before any real paper is uploaded |
| M14 | SSH as root with a password; host key accepted on first contact | **Open** | The password was given in chat for this deployment and should be changed. Move to a key and a non-root user |
| L1 | Password change accepted the same password | **Fixed** | |
| L3 | A NUL character gave a 500 | **Fixed** | Answers 422 |
| L4 | Word export failed once a control character was in the data | **Fixed** | Control characters are stripped in the export |
| L14 | HSTS dropped on HTML and assets | **Fixed** | Sent from the shared header file when the request is over TLS. Server check: header present |
| L15 | `bootstrap_admin_must_change=false` leaves the `.env` password as the administrator password | **Open, by the user's instruction** | The user asked for the sign-in `alip1` with a six-letter password. It should be changed after testing |
| L2, L5–L13 | Various | **Open** | Recorded in the review; none was changed |

## What the reviews confirmed as true

The core SQL is Appendix C verbatim apart from the two stated edits; the seed counts are right; T1–T7 equal
Appendix D; all 42 law rows equal Appendix A and are unverified; no DUPLICATE status; one tally line per seized
item; pass 4 never writes MATCHED; no code confirms a span or a boundary; nothing defaults to MISSING; no path
opens media contents; citations use file pages; search is isolated by case; no SQL injection, path traversal,
authentication bypass or CSRF gap was found; every id of another case answers 404.

## What neither review covered

The front end's source; the model-assisted stages in depth (they were added while the reviews ran); anything in
Docker (run only afterwards, by the builder); any real charge sheet.
