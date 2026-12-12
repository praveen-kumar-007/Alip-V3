# ALIP v3: redesign of the front end — plan and what was done

Written 1 December 2026. The brief is `docs/spec/ALIP_UI_Master_Prompt.md` ("make the UI user friendly, the
tables which are extracted should show in tables, make professional UI"). The design rules are in
`docs/DESIGN_SYSTEM.md`; the structure of the code is in `docs/FRONTEND_NOTES.md`.

All data used while building and checking is the SYNTHETIC demo case of `backend/scripts/devserver.py`.
No real case paper was used, and nothing was run on a real charge sheet.

## 1. What was inspected first

- `frontend/`: React 18.3 + TypeScript (strict) + Vite 6 + react-router-dom 6 + TanStack Query 5, plain CSS in
  three files, vitest. 17 screens in `src/pages`, a plain top navigation in `src/components/Layout.tsx`, a
  typed API layer in `src/api/`. Working and well tested (44 unit tests, 45 live tests), but visually basic:
  hand-written `<table>` markup on every screen, extracted values shown with database field names as headings
  and the words "not stated" in every empty cell, the tally and the seizure list drawn as stacks of cards.
- The API: `docs/api/openapi.json` and `backend/app/api/routes_*.py`. For each list the route's SQL was read
  to see exactly which fields a row carries before its columns were designed. In particular:
  `GET /overview` and the new fields of `GET /cases` (`routes_cases.py`), the extraction tables
  (`routes_review.py`: `GET /facts/tables`, `GET /cases/{id}/facts/{table}`), and how provenance is recorded
  (`created_by` / `suggested_by` = `rule:<name>`, `llm:<model>` or a user name; `backend/app/llm.py`,
  `pipeline/s8_extract.py`, `pipeline/s8b_llm.py`).
- `deploy/alip-headers.conf`: the Content-Security-Policy (own origin only; inline styles allowed, inline
  scripts not; fonts from the own origin only).
- `CLAUDE.md`: the design rules that the screens must keep (X99, nine statuses, PROBABLE with score and text,
  "both places" counted once, nothing merged, a page is never guessed).

## 2. Decisions and assumptions

| Decision | Reason |
|---|---|
| Same stack; **no new dependency** of any kind. | The brief forbids replacing what works; a table component of 350 lines covers what is needed. |
| Addresses kept. Only `/` changed: it is now the Overview (it used to redirect to `/cases`). | Old links inside the app and in the audit trail keep working. `/cases/1#job-12` still opens job 12. |
| Case screens are tabs under a case header, not a second side bar. | Eleven screens in the order of the work fit in one row and leave the full width to the tables. |
| Tally and Issues are tables first; the detail of a row opens in a drawer. PROBABLE lines are also shown in full above the table. | The owner asked for tables; the rule that a PROBABLE match always shows its score and both texts is kept without a click. |
| An extraction table hides the fields that no row of the case fills, behind a check box that says how many are hidden. | The accused table has 12 empty fields in the demo case; with them the filled ones do not fit. Nothing is hidden silently. |
| Display preferences are kept in `localStorage`, in one file. | The task asks for it; the earlier rule "nothing in browser storage" was about the session, which is untouched. |
| System font stack naming Inter first; no font file added. | No external request is allowed; no font file exists in the repository; adding one is an owner decision. |
| A ninth badge tone (muted plum) beyond the brief's palette. | The nine statuses must stay distinct without relying on colour pairs that already mean something. |

## 3. Phases and what was done in each

1. **Tokens and base** — `tokens.css` rewritten with the brief's palette, roles, type scale, 4px spacing,
   radii, shadows, layers, motion; `base.css` adapted; a test that measures contrast from the tokens.
2. **Shared components** — `DataTable`, `Pagination`, `SearchInput`, `FilterChips`, `Tabs`, `Drawer`,
   `TypedConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, `Kpi`, `PageHeader`, `Source` / `Confirmed` /
   `Provenance`, `Dash` / `Val`, `Icon`; `useWrite` can announce a saved write.
3. **Shell** — side bar by role with fold-to-icons, top bar with breadcrumb, case finder, help, user menu;
   case header with tabs; drawer navigation on small screens.
4. **Overview** — the new first screen from `GET /overview`, with an honest empty state.
5. **Cases** — data table with search, state filter with chip, sorting, paging, columns, density, row click.
6. **Case workspace** — the case overview split into Files / Reports and boundaries / Checks / Jobs; every
   other screen moved into the shell with a page header; every list converted to `DataTable`.
7. **Tests** — existing unit tests updated; new tests for the table, the shell, the Overview, the shared
   pieces, the tables of records and the typed delete; the live screen tests updated to the new screens.
8. **Visual check** — the demo API and `npm run dev`, a headless Edge driven over its debugging port,
   40 screenshots in `docs/evidence/ui/`, looked at one by one; the faults found were fixed and the set retaken.
9. **Documents** — this file, `DESIGN_SYSTEM.md`, `FRONTEND_NOTES.md`, and the "screens" section of Help.

Faults found by looking at the screenshots and fixed: the page scrolled sideways because text hidden for
screen readers escaped the table frame; opening the case overview scrolled the page down to the selected file;
"1 cases"; a heading starting in lower case ("no. in sheet"); `SENT_UP` wrapping over three lines; breadcrumb
items overlapping at tablet width; the row buttons scrolling out of view in wide tables; a missing favicon.

## 4. Screens

| Screen | Address | State |
|---|---|---|
| Sign in | `/signin` | restyled; show / hide password; says how a password is reset |
| Overview (new) | `/` | new |
| Cases | `/cases` | rebuilt as a data table |
| Case overview | `/cases/:id` (`?tab=reports|checks|jobs`) | rebuilt: KPI tiles, four tabs, files table + file panel, jobs table + drawer |
| Upload | `/cases/:id/upload` | restyled, behaviour unchanged |
| Pages | `/cases/:id/books/:bookId/pages/:n` | restyled, behaviour unchanged |
| Spans | `/cases/:id/books/:bookId/spans` | list as `DataTable`; shortcuts unchanged |
| Status board | `/cases/:id/status` | restyled; coverage as `DataTable`; grid unchanged |
| Issues | `/cases/:id/issues` (`?view=pages`) | table view added (default) with a drawer; page-by-page view kept |
| Parts | `/cases/:id/parts`, `/parts/:table`, `/parts/header-sources` | all three as `DataTable`; part switcher; provenance badges |
| Seizure list | `/cases/:id/seizures` (`?tab=memos|supplied`) | three tables instead of cards |
| Tally | `/cases/:id/register` | KPI tiles, items table + drawer, summary / unlisted / queue tables |
| Conflicts | `/cases/:id/conflicts` | restyled; article lists as `DataTable` |
| Search | `/cases/:id/search` | restyled, behaviour unchanged |
| Law table | `/law` | `DataTable` |
| Administration | `/admin` (`?tab=members|audit`) | three `DataTable`s; tabs in the address |
| Help | `/help` | content kept; "The screens" rewritten for the new navigation; "Reading a table" added |
| Change password | `/change-password` | restyled |
| Not found | any other address | empty state with a way back |

## 5. APIs used (none changed, none invented)

| Screen | Endpoints |
|---|---|
| Shell | `GET /auth/me`, `POST /auth/logout`, `GET /cases` (case finder, only once the box is used), `GET /cases/{id}` (breadcrumb; the same cached request as the case screen) |
| Overview | `GET /overview`, `POST /cases` |
| Cases | `GET /cases`, `POST /cases` |
| Case overview | `GET /cases/{id}`, `GET /cases/{id}/check-summary`, `GET /books/{id}`, `POST /books/{id}/continue`, `/finish`, `/reopen`, `/delete`, `GET /books/{id}/verify-file`, `POST /cases/{id}/delete`, `POST /extents/{id}/confirm`, `/reject`, `POST /cases/{id}/reports`, `GET /cases/{id}/jobs`, `GET /jobs/{id}` |
| All other screens | exactly the endpoints listed in `docs/FRONTEND_NOTES.md`, unchanged |

## 6. Left out, and why (missing APIs)

Nothing below was faked and no mock data was added.

| Item of the brief | Why it was not built |
|---|---|
| Relationship graph; entity explorer; entity resolution | No endpoint returns entities or relationships across tables. |
| Cross-case search; similar / linked cases | `GET /cases/{id}/search` searches one case only. |
| Location intelligence | No location data is returned. |
| Timeline | No endpoint returns dated events of a case in one list; building it would mean stitching extraction tables whose date fields differ per table. Left for an API. |
| Tasks, assignment, due dates, notifications | No task or assignment model in the API. The Overview's "Needs your attention" shows the real counts instead. |
| Assigned investigator / reviewer per case | Not in `GET /cases`. |
| Primary offence and incident date in the cases list | Not in `GET /cases` (they exist only inside the extraction tables of each case). |
| Bulk actions on selected cases | No bulk endpoint; a row selection with nothing to do was not added. |
| Drafts / archived cases, archive action | No such state in the API. |
| Guided multi-step "create case" | `POST /cases` takes a label, a court and notes; the rest is read from the upload. A one-step dialog that says so is used. |
| Forgot-password flow | The API has none; the sign-in page says an administrator resets passwords. |
| Research answers with citations (RAG) | No answer endpoint; Search returns passages with page citations and the reason each was returned. |
| Saved searches, recent searches | No endpoint; not kept in the browser either. |
| Report builder with preview, export history | Only the "not supplied" list exports (`/export/not-supplied.docx|pdf`); no preview or history endpoint. |
| Document version history | Each upload is a new file; no version endpoint. |
| Page thumbnails, zoom / rotate controls | Unchanged from before: a page list with span chips; the image fits its column. `GET /pages/{id}/image` returns one size. |
| Model and OCR configuration, system settings, data sources | No endpoint. The Overview shows whether the language model is on, its name and its calls in 24 hours, which the API does return. |
| Dark theme | Not required by the brief unless the product needs it. |
| Command palette | The case finder covers "go to a case"; a palette of commands was not built. |
| Per-case totals on the Overview's attention list when the user has several cases | `GET /overview` returns totals across cases; the lines are links only when there is exactly one case, and the per-file table gives the links otherwise. |

## 7. Risks and things to look at

- The look was checked in headless Edge at 1440, 900 and 390 pixels wide, on the synthetic case only (one case,
  4 files, 21 pages, at most a few dozen rows). Tables with thousands of rows were exercised only in unit tests
  (60 rows); `GET /cases/{id}/facts/{table}` can return up to 5,000 rows, which are filtered and sorted in the
  browser and shown 25 at a time.
- A PROBABLE tally line, an item found in both places, a conflict, a locked user and a failed job were seen
  only with stubbed data (unit tests), never on a screen with real answers: the demo case has none.
- No screen reader and no automated accessibility scanner was run.
- Wording that is new and should be read by the owner: the names of the tabs, the filter names on Cases, the
  three provenance words ("Rule", "Language model", a person's name), the empty states.
