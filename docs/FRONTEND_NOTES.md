# ALIP v3 front end: notes

First written 30 November 2026; rewritten 1 December 2026 after the redesign (new shell, Overview, one
reusable data table, new design system). Windows 11, Node 26.9.0, npm 11.19.1.
All data used for development and testing is the SYNTHETIC demo case that `backend/scripts/devserver.py`
builds from `backend/tests/synth.py`. No real case paper was used.

Read with: `docs/DESIGN_SYSTEM.md` (tokens, components and their rules) and `docs/UI_IMPLEMENTATION_PLAN.md`
(what was inspected, what was done, what was left out and why).

## 1. Structure

`frontend/` is one React 18 + TypeScript (strict) application built with Vite. Routing is react-router-dom 6,
server state is @tanstack/react-query 5. There is no UI kit and no CSS framework. Versions are pinned exactly in
`package.json`. **The redesign added no dependency.**

```
frontend/
  index.html, public/favicon.svg
  src/main.tsx, App.tsx (routes), auth.tsx (session), queryClient.ts
  src/api/         client.ts (fetch, CSRF, 401, errors, upload, download), endpoints.ts (one function per route), types.ts
  src/components/  Shell.tsx        side bar, top bar, breadcrumb, case finder, user menu; the navigation model
                   Layout.tsx       RequireAuth, PlainMain, CaseLayout (case header + tabs), FirstBook, useCase
                   DataTable.tsx    the one table (sort, filter, pages, columns, density, row click)
                   kit.tsx          PageHeader, Kpi, EmptyState, Dash/Val, Source/Confirmed/Provenance, SearchInput,
                                    FilterChips, Tabs, Pagination
                   ui.tsx           Loading, Skeleton, Empty, ErrorNote, QueryView, useWrite, Badge, Field, Section,
                                    CopyButton, PageLink, Quote, Dialog, ActionDialog, Drawer, TypedConfirmDialog
                   Toast.tsx        ToastProvider, useToast
                   icons.tsx        every icon, inline SVG
                   usePopup.ts      menus that close on Esc / outside click
                   PageViewer.tsx, DiffView.tsx, StatusBadge.tsx, StatusGrid.tsx, ChooseReading.tsx   (unchanged)
  src/pages/       one file per screen; src/pages/case/ holds the parts of the case overview
                   (BookPanel.tsx, Reports.tsx, Jobs.tsx)
  src/styles/      tokens.css, base.css, components.css, table.css, shell.css, screens.css
  src/lib/         format.ts (citation, dates, field labels, provenance), prefs.ts (display preferences)
  src/test/        setup.ts, stub.tsx (the app against a stubbed API)
  src/live/        harness.ts, api.live.test.ts, screens.live.test.tsx (tests against the real demo API)
```

Scripts: `dev`, `build` (typecheck, then `vite build` into `dist/`), `preview`, `lint`, `typecheck`, `test`,
and `test:live` (needs the demo API on port 8000; not part of `npm test`).

### Navigation

- **Side bar** (always): Overview `/`, Processing `/processing` (section 6), Cases `/cases`, Law table `/law`, Help `/help`; for an administrator also
  Users, Case members, Audit log (`/admin?tab=users|members|audit`). It folds to icons; the state is remembered.
- **Top bar**: breadcrumb, "Go to a case" (looks in label, FIR numbers, court, police station, notes of
  `GET /cases`), Help, user menu (name, role, Change password, Sign out).
- **Inside a case**: a header (label, FIR, police station, court, counts) and eleven tabs: Overview, Upload,
  Pages, Spans, Status board, Issues, Parts, Seizure list, Tally, Conflicts, Search.
- After sign-in the user lands on the Overview, or on the address first asked for.

### Screens, files and the endpoints each one calls

| Screen (route) | File | Endpoints |
|---|---|---|
| Sign in (`/signin`) | `pages/SignIn.tsx`, `auth.tsx` | `POST /auth/login`, `GET /auth/me`, `POST /auth/logout` |
| Change password (`/change-password`) | `pages/ChangePassword.tsx` | `POST /auth/change-password` |
| Overview (`/`; `/overview` redirects) | `pages/Overview.tsx` | `GET /overview` (refreshed every 30 s), `POST /cases` |
| Cases (`/cases`, `?state=`) | `pages/Cases.tsx` | `GET /cases`, `POST /cases` |
| Case overview (`/cases/:id`, `?tab=reports|checks|jobs`, `#job-N`) | `pages/CaseOverview.tsx`, `pages/case/BookPanel.tsx`, `Reports.tsx`, `Jobs.tsx` | `GET /cases/{id}`, `GET /cases/{id}/check-summary`, `GET /books/{id}`, `POST /books/{id}/continue`, `POST /books/{id}/finish`, `POST /books/{id}/reopen`, `POST /books/{id}/delete`, `POST /cases/{id}/delete`, `GET /books/{id}/verify-file`, `POST /extents/{id}/confirm`, `POST /extents/{id}/reject`, `POST /cases/{id}/reports`, `GET /cases/{id}/jobs`, `GET /jobs/{id}` |
| Upload (`/cases/:id/upload`) | `pages/Upload.tsx` | `POST /cases/{id}/books`, `POST /cases/{id}/books/supplementary` |
| Pages (`/cases/:id/books/:bookId/pages/:filePage`) | `pages/PageView.tsx`, `components/PageViewer.tsx`, `ChooseReading.tsx`, `DiffView.tsx` | `GET /books/{id}/pages`, `GET /pages/{id}/image`, `GET /pages/{id}/ocr`, `GET /books/{id}/spans`, `POST /disagreements/{id}/choose`, `PATCH /pages/{id}/printed-number` |
| Spans (`/cases/:id/books/:bookId/spans`, `?view=x99`, `?show=`, `?code=`) | `pages/Spans.tsx` | `GET /books/{id}/spans`, `GET /books/{id}/coverage`, `GET /segment-codes`, `POST /books/{id}/spans`, `PATCH /spans/{id}`, `POST /spans/{id}/confirm`, `.../unconfirm`, `.../reject` |
| Status board (`/cases/:id/status`) | `pages/StatusBoard.tsx`, `components/StatusGrid.tsx`, `StatusBadge.tsx` | `GET /cases/{id}/status-board`, `GET /segment-codes`, `GET /books/{id}/coverage`, `PUT /reports/{id}/status/{code}` |
| Issues (`/cases/:id/issues`, `?view=pages`, `?status=`, `?kind=`, `?book=`) | `pages/Issues.tsx` | `GET /cases/{id}/issues`, `GET /pages/{id}/ocr`, `GET /pages/{id}/image`, `POST /issues/{id}/resolve`, `POST /disagreements/{id}/choose` |
| Parts (`/cases/:id/parts`, `/parts/:table`, `/parts/header-sources`) | `pages/Parts.tsx` | `GET /cases/{id}/facts`, `GET /facts/tables`, `GET /cases/{id}/facts/{table}`, `POST /cases/{id}/facts/{table}`, `POST .../{fact_id}/confirm`, `GET /cases/{id}/header-sources`, `GET /books/{id}/spans` |
| Seizure list (`/cases/:id/seizures`, `?tab=memos|supplied`, `?memo=`) | `pages/Seizures.tsx` | `GET /cases/{id}/seizures`, `GET /cases/{id}/supplied` |
| Tally (`/cases/:id/register`, `?tab=summary|unlisted|queue`, `?position=`) | `pages/Register.tsx` | `GET /cases/{id}/register`, `POST /cases/{id}/retally`, `POST /tally/{id}/confirm`, `.../reject`, `.../partial`, `GET /cases/{id}/export/not-supplied.docx` and `.pdf` |
| Conflicts (`/cases/:id/conflicts`) | `pages/Conflicts.tsx` | `GET /cases/{id}/conflicts`, `GET /cases/{id}/supplied`, `GET /books/{id}/pages`, `GET /pages/{id}/image`, `POST /cases/{id}/conflicts/decision` |
| Search (`/cases/:id/search`) | `pages/Search.tsx` | `GET /cases/{id}/search`, `GET /segment-codes` |
| Law table (`/law`) | `pages/Law.tsx` | `GET /law/sections`, `POST /law/sections/{id}/verify` |
| Administration (`/admin`, `?tab=members|audit`) | `pages/Admin.tsx` | `GET/POST /admin/users`, `PATCH /admin/users/{id}`, `GET/POST /cases/{id}/members`, `DELETE /cases/{id}/members/{user_id}`, `GET /admin/audit`, `GET /admin/audit/verify` |
| Help (`/help`) | `pages/Help.tsx` | `GET /segment-codes` |

Routes of the API that no screen uses: `GET /cases/{id}/reports` (the same data comes with the case),
`GET /cases/{id}/not-supplied-per-accused`, `GET /cases/{id}/search/context`, `GET /books/{id}/file`.

### Where extracted records are shown as tables

Every one of these is a `DataTable` (headings in words, sorting, filter box, count, paging, sticky headings,
sideways scroll inside the frame, tabular numerals, a dash for an empty value):

| Records | Screen | Source-page link | Provenance shown |
|---|---|---|---|
| The parts and their counts | Parts | — | — |
| The values of one part (accused, witnesses, offences, property, statements, …: every table of `GET /facts/tables`) | Parts → a part | yes | Read by (rule / language model / person), Confirmed by |
| Header fields and where each was read | Parts → header sources | yes | Read by, Confirmed by |
| Seized items; seizure memos; supplied documents | Seizure list (three tabs) | yes | Read by / confirmed (items, memos) |
| Tally lines; summary by memo; supplied but not listed; waiting to be tallied | Tally (four tabs) | yes (listed on, supplied at) | Confirmed by |
| Articles of a conflict | Conflicts | yes | — |
| Issues | Issues → "As a table" | yes | Raised by, Closed by |
| Spans | Spans | yes | Suggested by, Confirmed by |
| Files; index rows; page-number runs; checks; jobs; job stages; ways a report number is written | Case overview | yes where a row has a page | Source (index rows) |
| Coverage of each file | Status board | — | — |
| Law sections; sections not in the table | Law table | — | Checked? |
| Users; case members; audit log | Administration | — | — |
| Cases; files waiting for review; recent jobs; recent cases; open issues by kind | Cases, Overview | — | — |
| All segment codes | Help | — | — |

Not a `DataTable` on purpose: the status board (a keyboard grid), search results (passages of text), the
report cards with their boundary forms, the "where it was found" lines inside a tally detail, and four short
explanatory tables in Help and the shortcut list (plain `.table`).

### How the rules are met

- **Auth.** Base URL is `/api/v1` (Vite proxies `/api` to `http://127.0.0.1:8000`; override with `ALIP_API_TARGET`).
  Every request uses `credentials: "include"`. The CSRF token is a module variable in `api/client.ts`, set from the
  answers of `/auth/login` and `/auth/me`, sent as `X-CSRF-Token` on every non-GET. A 401 clears the token, empties
  the query cache and shows the sign-in page; after sign-in the user returns to the address first asked for.
  `must_change_password` forces `/change-password`. None of this changed in the redesign.
- **Browser storage.** Only `src/lib/prefs.ts` may use `localStorage` (ESLint forbids it everywhere else), and
  only for display preferences: side bar folded, and per table the hidden columns, density and page size. Nothing
  about a session, a user or a case is stored. Every call is in `try`/`catch`.
- **Roles.** `canWrite` (reviewer and above) and `isAdmin` from `auth.tsx` decide which controls exist. The
  server decides again on every request.
- **Errors.** `ErrorNote` shows `detail`; with `rule` it adds `Rule: <rule>`; `request_id` is shown as a reference.
- **Paper text is data.** Rendered only as React text nodes. ESLint forbids `dangerouslySetInnerHTML`, `innerHTML`, `eval`.
- **No third-party network.** System font stack; no CDN, analytics or external asset. The only strings starting
  with `http` in `dist/assets` are XML namespaces and one React error-decoder address inside React's own messages
  (not fetched). Checked with `grep` after the build.
- **Pages.** `PageLink` renders every page reference as a link to the page viewer, always as a FILE page; a missing
  page is "page not recorded".
- **Nothing invented.** An empty value in a table is a dash (read out as "not stated"); in running text it is "not
  stated", "page not recorded", "nobody yet". An undecided status cell says "to decide".
- **States.** Every read has a loading state (status line + skeleton), an error state with "Try again", and an
  empty state; a whole empty screen says what to do next.
- **Confirmation.** Reject / unconfirm / decide / deactivate / role change / reopen / mark verified go through
  `ActionDialog`. Delete file and delete case go through `TypedConfirmDialog`: the button is disabled until the
  exact file name or case label is typed, and the typed words are what is sent as `confirm`.
- **Keyboard shortcuts on Spans** (the `?` button or key): `j`/`↓`, `k`/`↑` select; `c` confirm; `r` reject;
  `u` unconfirm; `e` edit; `n` new span; `o` open page. Page viewer: left / right arrows. Unchanged.

## 2. Commands run on 1 December 2026 and their real output

All from `frontend/`.

`npm run lint`

```
> alip-v3-frontend@0.1.0 lint
> eslint . --max-warnings 0

LINT EXIT 0
```

`npm run typecheck`

```
> alip-v3-frontend@0.1.0 typecheck
> tsc --noEmit

TYPECHECK EXIT 0
```

`npm test` (colour codes removed)

```
 RUN  v3.2.7 C:/Users/impra/Desktop/New Alip/Alip V3/frontend
 ✓ src/styles/tokens.test.ts (30 tests) 10ms
 ✓ src/api/client.test.ts (10 tests) 22ms
 ✓ src/components/kit.test.tsx (8 tests) 1109ms
 ✓ src/components/components.test.tsx (19 tests) 1131ms
 ✓ src/pages/Overview.test.tsx (5 tests) 642ms
 ✓ src/pages/pages.test.tsx (13 tests) 852ms
 ✓ src/components/Shell.test.tsx (7 tests) 1001ms
 ✓ src/components/DataTable.test.tsx (10 tests) 1595ms
 ✓ src/pages/evidence.test.tsx (2 tests) 1123ms
 ✓ src/pages/tables.test.tsx (5 tests) 1747ms
 Test Files  10 passed (10)
      Tests  109 passed (109)
   Duration  5.37s
TEST EXIT 0
```

`npm run build`

```
> alip-v3-frontend@0.1.0 build
> tsc --noEmit && vite build

vite v6.4.6 building for production...
✓ 121 modules transformed.
dist/index.html                   0.56 kB │ gzip:   0.33 kB
dist/assets/index-3QI4v8QU.css   39.99 kB │ gzip:   8.57 kB
dist/assets/index-BQr7PJer.js   443.89 kB │ gzip: 133.08 kB
✓ built in 700ms
BUILD EXIT 0
```

(Before the redesign: CSS 18.70 kB, JS 368.16 kB, 106 modules, 44 tests.)

What the 109 unit tests cover, beyond the 44 that existed (all kept; one, the tally test, was changed to open
the item from the table): the measured contrast of 28 text/background pairs and the exact palette; `DataTable`
(headings, dash for empty, three-state sort with numbers and empty values, filter with count and "clear",
25-row pages and page size, back to page one on filtering, empty table, row click against a link inside the row,
Enter on a row, the Columns menu, density, remembered preferences, the plain form); the shell (links by role,
`aria-current`, skip link, fold and remember, breadcrumb, case tabs, the case finder by keyboard, user menu and
sign-out with the CSRF header); the Overview (fresh system for a reviewer and for a reader, counts and their
links, no links with several cases, the error state); provenance badges, `Tabs` by keyboard,
`TypedConfirmDialog`, `Toast`; Cases as a table with search / filter / chip / row click; a part's values as a
table with readable headings, page link, provenance, sort, "only to confirm" and Confirm with the CSRF header;
the seizure tables; delete case with the typed label and what is sent.

`npm run test:live` — demo API started with `devserver.py --port 8000` (not `--fresh`: the database was the one
left by the earlier live runs).

```
src/live/screens.live.test.tsx   Test Files 1 passed (1)   Tests 20 passed (20)      (after the tests were updated to the new screens)
[live-ui] Mark finished refusal shown: The file was not marked finished.book 1 cannot be finished: page rows 12/12, pages without a span 0, pages only in X99 0, pages without a confirmed span 4, missing status rows 19, statuses that contradict the spans 0, statuses not confirmed by a person 13, open high-severity issues 4Rule: book_finish_gate
[live-ui] span “M03 FIR / station-diary extract” confirmed from the Spans screen; unconfirmed spans 2 -> 1
[live-ui] status refusal shown for M11 Written complaint, CS 116/02: to decide: The status was not saved.new row for relation "segment_status" violates check constraint "segment_status_check"Rule: segment_status_check
[live-ui] reading chosen inline on the Issues screen for synthetic-supplementary.pdf, file page 1
[live-ui] register rows: item 1 = SUPPLIED / IN CHARGE SHEET BUNDLE; item 2 = NOT SUPPLIED / NOT FOUND YET; item 3 = NOT SUPPLIED / NOT FOUND YET; item 4 = NOT SUPPLIED / NOT FOUND YET
[live-ui] audit chain as the server reports it: intact=false, rows=107, broken=[1,2,…,55]

src/live/api.live.test.ts        24 passed, 1 failed (25)   (this file was not changed; run once, before the screen tests were updated)
 × administrator > reads the audit log with filters and pages through it by next_before_id; the chain is intact
   → expected { rows: 96, intact: false, …(1) } to match object { intact: true, broken: [] }
```

**The one failure is not in the front end.** On this demo database `GET /admin/audit/verify` answers that rows
1 to 55 of the audit log do not match their stored hash. The front end only shows that answer (the screen test
was changed to assert that it shows whichever verdict the server gives). Why the demo database's first 55 rows
fail was not investigated: it needs someone to look at the back end, or to check whether `devserver.py --fresh`
gives an intact chain again.

## 3. What was looked at in a browser

A headless Microsoft Edge (already installed; nothing was downloaded) was driven over its debugging port by a
short Node script (Node's built-in WebSocket; no package added). It signed in through the form as the demo
administrator against `npm run dev` + the demo API and took **40 screenshots**, in `docs/evidence/ui/`:
sign-in; Overview; Cases; the four tabs of the case overview; a job drawer; Upload; the page viewer; Spans;
Status board; Issues (both views); Parts (list, accused, witnesses, header sources); the three seizure tables;
Tally and an item drawer; Conflicts; Search; Law; the three administration tabs; Help; the folded side bar; the
user menu; the delete-case dialog; Overview and a part at 900px; Cases, a case and the menu drawer at 390px;
Change password; the "no screen at this address" page.

For every screen the script also recorded the `h1`, any alert, the number of tables and rows, and whether the
page was wider than the window. After the fixes listed in `UI_IMPLEMENTATION_PLAN.md` no screen scrolled
sideways and the browser console showed no error other than the expected 401 of `/auth/me` before sign-in.

The servers started for this were stopped afterwards, and the embedded PostgreSQL was shut down with
`pg_ctl stop -D backend/.pgdev -m fast`.

## 4. NOT done or NOT verified

- **Seen in one browser only** (Edge, headless), on the synthetic case, as administrator. The reader's and
  reviewer's screens were exercised by the tests, not looked at. Firefox and Safari were not tried.
- **No interaction was watched in the browser beyond what the screenshots show**: hover and focus rings,
  keyboard travel, the toast, the real file download and the clipboard copy were covered by jsdom tests only.
- **No screen reader, no automated accessibility scanner.** Contrast is measured for the token pairs only.
- **Shown only with stubbed data, never with real answers:** a PROBABLE tally line, an item IN BOTH PLACES, a
  conflict with its articles and two page images, a row suggested by the language model (the demo runs with the
  model switched off), the Overview with several cases, the Overview of an empty system.
- **Never rendered with any data:** "supplied but not listed", supplied-side conflicts, the law "not found"
  list, a locked user, a failed job.
- **Not exercised against the live API through the new screens:** create case, delete file, delete case (unit
  test with a stub only: deleting the demo case would have destroyed the data the other checks need), add report
  by hand, reject a boundary, Continue processing, reopen, the success path of add / correct a value.
- **The upload's `XMLHttpRequest` path** is unchanged and still not executed for real by a test.
- **Large tables.** Sorting and filtering happen in the browser. 60 rows were tested; 5,000 (the API's limit for a
  part) were not timed.
- **Page list, not thumbnails; span pages are typed, not picked** — as before.
- **Hard-coded lists** that do not come from the API, as before: the seven report types, the three roles, the
  three search modes, the issue statuses; and new: the six state filters on Cases and the words for the five file states.
- **Brief items not built** because the API cannot support them: see `UI_IMPLEMENTATION_PLAN.md`, section 6.
- No Dockerfile or nginx change was made; `dist/` now also contains `favicon.svg`.
- No test was run on a real charge sheet.

## 5. Questions

1. Are the three provenance words right for the office: "Rule", "Language model", and the person's name?
2. Should an extraction table hide the fields that no row fills (as now, with a check box to show them), or
   always show every field?
3. Is a page list enough in the page viewer, or are image thumbnails wanted? (Unchanged question.)
4. Should Inter be shipped as a local font file so that every computer shows the same letters?

## 6. Processing screen (added 1 December 2026, after the redesign)

The owner uploaded a 446-page file and could not tell whether it was being read or had stopped. The Processing
screen answers that from one endpoint, `GET /api/v1/processing` (`backend/app/services/processing.py`; the back
end was written separately and was not touched from the front end).

| Where | File | What is shown |
|---|---|---|
| Processing (`/processing`), side bar under Work, between Overview and Cases | `pages/Processing.tsx` | Five tiles (running, queued, waiting for your review, failed, finished in the last 24 hours). "Working now": one card per running or queued job with the file (link), the case (link), the phase in words, the percentage of the whole job with a bar, the stage with its exact count ("212 of 446 pages (47.5%)"), time in the stage, estimated time left for the stage (marked "estimate"), the last sign of life, a red alert when `stalled`, and every stage as a stepper. A queued job shows its place in the queue. "Recent": a `DataTable` of the other jobs (file, case, what, status, done, started, finished, took, error); a row opens the job drawer; a `waiting_review` row has "Review now" to the Spans of that file. |
| Side bar | `components/Shell.tsx` | A count beside "Processing": running + queued. Hidden when it is zero. |
| Case overview, Jobs tab | `pages/case/Jobs.tsx` | A "Done" column with the same bar; the drawer shows the bar and the stepper above the stage log. |
| Case overview, file panel | `pages/case/BookPanel.tsx` | While a job for the file is queued or running: "Continue processing" and "Mark finished" are not drawn, and the progress is shown in their place with a link to the Processing screen. |
| Overview, Recent jobs | `pages/Overview.tsx` | The stage column shows the bar for a job that is running or queued. |
| Help | `pages/Help.tsx` | "Processing" under "The screens" (watching the progress) and an entry under "When something looks wrong". |

Shared code: `components/Progress.tsx` (`useProcessing`, `ProgressBar`, `JobProgress`, `Stepper`, and the
words: `phaseWords`, `stageCount`, `signOfLife`, `formatDuration`, `formatPercent`). Types `Processing`,
`ProcessingJob`, `ProcessingStage` in `api/types.ts`; `processing()` in `api/endpoints.ts`.

Rules kept:

- **One request for every display.** All five places read the same cached query (`["processing"]`). It is asked
  again every 3 seconds while any job is running or queued and every 15 seconds otherwise; TanStack Query stops
  the interval while the browser tab is hidden. The page shows "updated hh:mm:ss" from the time of the last answer.
  Because the side bar shows the count, this request now runs on every screen.
- **No made-up percentage.** When `stage_done` / `stage_total` are null the stage line says "no count for this
  stage", the stage bar has no value (a moving block; `aria-valuetext="no count"`), and the job percentage is still
  the one the server sent. The time left is shown only when `eta_seconds` is given, and always with the word "estimate".
- **Two numbers, named apart.** The large percentage is "of the whole job" (the server weights the stages); the
  count beside the stage is exact. They are labelled so that they are not confused.
- **Stalled is said in words and in red**, with how long the worker has been silent; the bar turns red.

### Commands and real output (1 December 2026, from `frontend/`)

```
npm run lint       -> eslint . --max-warnings 0     LINT EXIT 0
npm run typecheck  -> tsc --noEmit                  TYPECHECK EXIT 0
npm test           ->
 ✓ src/styles/tokens.test.ts (30 tests)
 ✓ src/api/client.test.ts (10 tests)
 ✓ src/pages/Overview.test.tsx (5 tests)
 ✓ src/components/kit.test.tsx (8 tests)
 ✓ src/components/components.test.tsx (19 tests)
 ✓ src/pages/Processing.test.tsx (10 tests)
 ✓ src/pages/pages.test.tsx (13 tests)
 ✓ src/components/Shell.test.tsx (7 tests)
 ✓ src/components/DataTable.test.tsx (10 tests)
 ✓ src/pages/evidence.test.tsx (2 tests)
 ✓ src/pages/tables.test.tsx (5 tests)
 Test Files  11 passed (11)
      Tests  119 passed (119)
npm run build      ->
 ✓ 123 modules transformed.
 dist/index.html                   0.56 kB │ gzip:   0.33 kB
 dist/assets/index-DCm8U5tF.css   42.89 kB │ gzip:   9.13 kB
 dist/assets/index-C9IDrVl-.js   458.47 kB │ gzip: 137.45 kB
npm run test:live  (demo API on port 8000, not --fresh) ->
 Test Files  1 failed | 1 passed (2)      Tests  1 failed | 44 passed (45)
 × administrator > reads the audit log ...; the chain is intact
   → expected { rows: 141, intact: false, …(1) } to match object { intact: true, broken: [] }
```

The live failure is the same one as in section 2 (the audit chain of this demo database), not the front end.

The 10 tests of `Processing.test.tsx` (stubbed answers, SYNTHETIC): durations, percentages and the stage count
in words; the bar as a `progressbar` with and without a value; a running job (every item of the card, the
stepper, the tiles, "updated", the 3-second note, the count in the side bar); a stage without a count; a stalled
job; a queued job with its place, and the Recent table with "Review now", the error and the job drawer; the
empty state and the 15-second note when nothing is working; the error state; the file panel hiding the two
buttons while a job is working, and showing them when there is none.

### What was looked at in the browser

Ten more screenshots in `docs/evidence/ui/` (40 to 49), taken as before with headless Edge.

- **Real answers of the demo API:** `40-processing-live-demo.png` (nothing running: the tiles, "The worker is
  idle", the Recent table with the real jobs of the demo case, "Review now" on the waiting ones) and `46-case-jobs-live-demo.png`.
  Before that, `GET /processing` was called with curl as the demo administrator and its fields were compared with
  the types.
- **Stubbed in the browser (file names end in `-STUBBED`):** a job on the demo server ends in under a second, so a
  running, a queued, a stalled and a no-count job were shown by replacing the answer of `GET /processing` inside
  the browser with SYNTHETIC jobs (every stubbed file name says "stubbed"). All other requests on those screens
  were real. 41 running + queued + recent, 42 stalled, 43 no count, 44 empty, 45 the file panel while working,
  47 Overview, 48 phone width, 49 folded side bar.

No screen scrolled sideways; the console showed nothing but the 401 of `/auth/me` before sign-in.

### Not done or not verified

- **A real running job was never seen on screen.** The percentage moving, the count going up and the change from
  3 to 15 seconds were not watched; the refresh intervals are set in code and stated on the page, but no test
  advances a clock to prove the refetch.
- **Pausing in a hidden tab** relies on TanStack Query (`refetchIntervalInBackground: false`); it was not observed.
- The Overview's progress cell and the Jobs tab's "Done" column were not looked at with a running job (the stubbed
  Overview screenshot does not reach the Recent jobs table; no unit test covers these two cells).
- The stage labels and the weights come from the server; the front end adds only the phase words ("Reading the
  file", "Extracting after review", "Running the tally again", "Rebuilding the search index").
- The file panel hides the two buttons only once the processing answer has arrived (up to 15 seconds after a
  job is queued from another browser; at once in the same browser, because a write refreshes every query).
