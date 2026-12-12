# ALIP v3 design system

Written 1 December 2026 with the redesign of the front end. It follows the owner's brief
(`docs/spec/ALIP_UI_Master_Prompt.md`). Everything described here is in `frontend/src/styles/` and
`frontend/src/components/`; nothing comes from a UI kit or a CSS framework.

## 1. What the look is for

ALIP is used by lawyers to check what a machine read against the paper. The interface therefore:

- stays quiet: neutral surfaces, one accent, colour only where it carries a meaning;
- is dense where the work is dense (tables), and never decorative: no gradients, no glass, no glow,
  no animation except a 120 ms change of state and the loading pulse;
- always says where a value came from (a rule, the language model, a named person) and whether a person
  confirmed it, in words as well as colour;
- never prints a value the record does not hold: an empty value is a muted dash, read out as "not stated".

One light theme. There is no dark theme (the brief asks for one only if the product needs it).

## 2. Tokens (`styles/tokens.css`)

All values are CSS variables on `:root`. Screens use the role names, not the raw colours.

### Colour: the palette of the brief

| Token | Value | Used for |
|---|---|---|
| `--ink` | `#17212B` | primary text |
| `--navy` | `#182B3A` | side bar, sign-in panel, avatar |
| `--canvas` | `#F5F4F0` | the page behind the surfaces |
| `--white` | `#FFFFFF` | cards, tables, top bar |
| `--slate` | `#66727D` | icons, the edge of a hovered control |
| `--line` | `#DCE1E4` | borders |
| `--teal` | `#287C78` | the one accent: primary button, open tab, selected row, focus ring |
| `--brass` | `#A8874A` | the language-model mark (as a tint), the brand mark on navy |
| `--red` | `#B64C4C` | destructive action, error, serious issue |
| `--amber` | `#B98236` | waiting, caution |
| `--green` | `#4E8068` | done, confirmed, clean |

### Colour: roles

| Token | Value | Note |
|---|---|---|
| `--text` | ink | |
| `--text-muted` | `#5C6873` | slate one step darker, because slate itself is 4.47:1 on the canvas (below AA) |
| `--link` / `--link-hover` | `#1E605D` / `#174C4A` | teal darkened for text |
| `--surface-2`, `--surface-hover` | `#F8F8F6`, `#F1F3F3` | table heading, hover |
| `--border-strong` | `#B4BDC4` | the edge of an input |
| `--navy-2`, `--navy-3` | `#223A4D`, `#2D4A60` | hover and current item in the side bar |
| `--focus` / `--focus-on-dark` | teal / `#E6CF9C` | focus ring on light / on navy |
| `--selected-bg` | `#E9F2F1` | selected row, current page in the page list |

### Colour: status tones

Each tone is a background, a border and a text colour. A badge always contains a word.

| Tone | Text on background | Meaning everywhere |
|---|---|---|
| `ok` | `#2F5B46` on `#E9F1EC` | confirmed by a person, finished, clean, supplied, PRESENT, original |
| `warn` | `#7A5216` on `#F8EFDF` | waiting for a person, open, partial, [verify] |
| `bad` | `#8E3535` on `#F8E9E9` | failed, serious, MISSING, not supplied, refusal |
| `info` | `#1E605D` on `#E6F1F0` | neutral information, entered by a named person, xerox, in the bundle |
| `ai` | `#6F5624` on `#F5EFE2` | suggested by the language model |
| `violet` | `#584568` on `#EFEBF2` | MISFILED, supplementary file, found in both places (a ninth tone was needed so that the nine statuses stay distinct; it is a muted plum, not in the brief's list) |
| `neutral` | `#3C4853` on `#EEF0F1` | written by an exact rule, NA, deactivated |
| `pending` | `#3C4853` on white, dashed border | nobody has decided: "to decide", "not confirmed", "unknown" |

Contrast is measured, not assumed: `src/styles/tokens.test.ts` reads `tokens.css` and checks 28 text/background
pairs for 4.5:1 and the focus rings and control edges for 3:1 with the WCAG 2 formula. It runs with `npm test`.

### Type

- `--font`: `Inter, "Segoe UI Variable Text", "Segoe UI", system-ui, …`. **No font file is shipped or fetched.**
  Inter is used when it is installed on the computer; otherwise the system's interface font. (The server's
  Content-Security-Policy allows fonts from the app's own origin only; adding Inter as a local file is possible
  later and needs no other change.)
- `--font-mono`: ids, codes, hashes, FIR numbers, IP addresses.
- `--font-paper` (Georgia / Times): only for words quoted from the papers, so that they are never mistaken for
  the system's own words.

| Token | Size | Used for |
|---|---|---|
| `--fs-display` | 24px / 650 | page title (`h1`), one per screen |
| `--fs-section` | 17px / 650 | section heading (`h2`) |
| `--fs-panel` | 15px / 650 | card and panel heading (`h3`) |
| `--fs-body` | 14px | body |
| `--fs-meta` | 13px | secondary text, compact table rows, small buttons |
| `--fs-micro` | 12px | table headings, badges, labels above values |

Numbers in tables, counts, dates and page references use tabular numerals (`.num`, `.tnum`, `.page-link`).

### Space, shape, depth, layers, motion

- Space: a 4px scale, `--s1` 4 … `--s10` 40.
- Radius: 3px (badges), 4px (controls), 6px (cards, tables, dialogs). Nothing is pill-shaped except the avatar.
- Shadow: `--shadow` (a hairline under cards), `--shadow-pop` (menus), `--shadow-modal` (dialogs). No glow.
- Layers: sticky 5, top bar 20, side bar 30, pop-up 40, dialog 50, toast 60.
- Motion: `--fast` 120ms. `prefers-reduced-motion` switches every animation and transition off.
- Breakpoints: 1000px (the side bar becomes a drawer, two-column layouts stack) and 640px (phone).
- Layout: side bar 232px (56px folded), top bar 52px, content at most 1520px wide.

## 3. Components

| Component | File | Rules |
|---|---|---|
| App shell | `Shell.tsx`, `Layout.tsx`, `styles/shell.css` | Side bar (Work, Reference, Administration for administrators), top bar (breadcrumb, "Go to a case", Help, user menu). The fold button is at the foot of the side bar; its state is remembered. Below 1000px the side bar opens from the menu button and closes when a screen is chosen. |
| Case header and tabs | `Layout.tsx` | Label, FIR number, police station, court, counts; then the eleven screens of the case as tabs in the order of the work. The Upload button is shown to reviewers only. |
| `PageHeader` | `kit.tsx` | The one `h1`, an explanatory sentence, actions on the right, an optional "back" link above the title. |
| `DataTable` | `DataTable.tsx`, `styles/table.css` | See section 4. |
| `Pagination` | `kit.tsx` | "1–25 of 60 cases", rows per page (10/25/50/100), Previous / Next. |
| `SearchInput`, `FilterChips` | `kit.tsx` | A search box with an icon; the filters in use as chips with a remove button and "Clear all". |
| `Tabs` | `kit.tsx` | `role="tablist"`; left/right arrows, Home, End; an optional count on each tab. |
| `Dialog`, `ActionDialog` | `ui.tsx` | Modal; focus moves in, Tab stays inside, Esc closes, focus returns. `ActionDialog` asks before an action recorded in the user's name, with a note where the API takes one, and shows the server's refusal inside. |
| `TypedConfirmDialog` | `ui.tsx` | For what cannot be undone (delete file, delete case). The red button is disabled until the exact name is typed; the typed words are sent to the server, which checks them again. |
| `Drawer` | `ui.tsx` | The same dialog drawn on the right edge: the details of one table row (a job, an issue, a tally line). |
| `Toast` | `Toast.tsx` | A short confirmation of a write the server accepted. Announced politely, closes itself after 6 seconds or by its button. **A refusal is never shown only as a toast**: it stays beside the control (`ErrorNote`). |
| `Skeleton`, `Loading` | `ui.tsx` | Grey bars where content is about to appear, with a status line in words. |
| `EmptyState`, `Empty` | `kit.tsx`, `ui.tsx` | `EmptyState` for a whole screen with nothing in it (icon, sentence, the next action). `Empty` for a small empty part. |
| `ErrorNote` | `ui.tsx` | The server's own sentence, the database rule that refused (`Rule: …`), the request reference. |
| `Kpi` | `kit.tsx` | A number with its label and an optional hint; a link when there is one place to go. A coloured left edge only when the number means something (red serious, amber waiting, green clean). |
| `Badge`, `StatusBadge` | `ui.tsx`, `StatusBadge.tsx` | A word in a tone. Never an icon alone. |
| `Source`, `Confirmed`, `Provenance` | `kit.tsx` | Who or what wrote a row: `Rule` (neutral), `Language model` (brass), a person's name (teal); and `✓ name` or `not confirmed`. Decided from `created_by` / `suggested_by` (`rule:…`, `llm:…`, a user name) and `confirmed_by`. |
| `Dash`, `Val` | `kit.tsx` | An empty value: "—" with the hidden text "not stated". |
| `PageLink` | `ui.tsx` | Every page reference is a link to the page viewer and always names the FILE page; without a page it says "page not recorded". |
| `Quote`, `.paper-text` | `ui.tsx` | Words from the papers, in the paper font on a warm ground. |
| `Icon` | `icons.tsx` | 36 line icons drawn inline as SVG, 16px or 20px, `aria-hidden` unless a label is given. |

Buttons: default (white, bordered), `btn-primary` (teal; one per group), `btn-danger` (red outline; red fill
only for the submit button inside a dialog), `btn-quiet` (text only), `btn-small`, `btn-icon`. States: hover,
pressed (`aria-pressed`), disabled at 50%, focus ring.

## 4. The data table

Every list of records is drawn by `DataTable`. A caller describes columns; it gets the rest.

```tsx
<DataTable
  rows={items} rowKey={(i) => i.id} caption="Seized items" noun="items"
  prefsKey="seized-items"              // remembers columns, density and page size
  columns={[
    { id: "no", header: "Item no.", value: (i) => i.item_no, kind: "nowrap", fixed: true },
    { id: "page", header: "Source page", value: (i) => i.page_ref, cell: (i) => <PageLink … /> },
  ]}
/>
```

- **Headings** are plain words ("Source page", "Read by", "Father name"), never database names. Extraction
  fields are turned into words by `fieldLabel` (`fir_no` → "FIR no.").
- **Sorting**: a click on a heading sorts ascending, a second descending, a third returns to the server's order.
  Numbers sort as numbers, "p. 9" before "p. 12", capital letters do not matter, empty values are always last.
  `aria-sort` is set. A table whose order has a meaning (spans in page order, the audit log) switches sorting off.
- **Filter box**: looks in every column, including hidden ones. The count says "3 of 40 items".
- **Pages**: 25 rows by default; the pager appears when there are more than ten rows.
- **Scrolling**: the table scrolls inside its own frame, sideways and (above 72% of the window height)
  downwards; its headings stay in view. The page itself never scrolls sideways.
- **Columns** menu and **Compact rows** switch appear when `prefsKey` is given; both are remembered per table.
  A `fixed` column cannot be hidden; a `hiddenByDefault` column starts off.
- **Cells**: `kind` is `mono` (ids), `wide` (long text, at least 260px), `medium`, `nowrap` (dates, page
  references) or `actions` (buttons; this column stays at the right edge while the rest scrolls, except on a phone).
  `align: "right"` for numbers.
- **Rows**: with `onRowClick` a row opens on a click, Enter or Space; a link or button inside the row keeps its
  own action, and selecting text does not open the row.
- **Empty**: no rows gives the caller's sentence; a filter that matches nothing offers "Clear the filter".
- `plain` gives a bare table (no toolbar, no paging) for a handful of rows inside a card.

Do: use the server's own words for a status (`SUPPLIED`, `IN BOTH PLACES`). Do not: translate a status into a
colour only, add a column that the endpoint does not return, or show `null`.

## 5. Accessibility

- Skip link to `#main`; one `h1` per screen; landmarks: side bar (`aside`), `nav` "Main", `nav` "Where you
  are", `nav` "Screens of this case", `main`.
- One focus ring (2px teal, 2px offset; brass on the navy side bar). Everything is reachable by Tab; the
  current screen carries `aria-current="page"`.
- Colour is never the only sign: every badge is a word, a refused write is a sentence, a sorted column has an
  arrow and `aria-sort`.
- Dialogs and drawers trap the focus, close on Esc and return the focus. Menus close on Esc and on a click outside.
- The case finder is a combobox with a listbox (arrows, Enter, Esc).
- Status changes are announced: loading lines and counts are `role="status"`, refusals `role="alert"`, toasts polite.
- Tables are real tables with a caption, `scope` on headings and a row heading.
- The status board is a grid with roving tabindex (unchanged from the earlier build).
- Reduced motion is respected.

Not checked: a screen reader was not run, and no automated accessibility scanner was used.

## 6. Responsive rules

| Width | What changes |
|---|---|
| above 1000px | Side bar fixed on the left (232px, or 56px folded). Two-column layouts. |
| 1000px and below | Side bar becomes a drawer opened by the menu button. Columns stack. Tables keep their columns and scroll sideways inside their frame. |
| 640px and below | The breadcrumb keeps only the open screen; the case finder and the user's name are hidden (the avatar still opens the menu); the table toolbar stacks; the buttons column is no longer pinned. |

## 7. Storage in the browser

`src/lib/prefs.ts` is the only file that may use `localStorage` (ESLint enforces it). It keeps display
preferences only: whether the side bar is folded, and per table the hidden columns, density and page size. Every
call is wrapped in `try`/`catch`; without storage the app behaves the same and forgets the preference on reload.
The sign-in stays in an HttpOnly cookie and the CSRF token in memory, as before.

## 8. Content Security Policy

The server sends `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self'; connect-src 'self'`
(`deploy/alip-headers.conf`). The app loads one script and one style sheet from its own origin, a local
`favicon.svg`, and nothing else. There is no inline script. The `style` attribute is used in two places only
(the width of the bars on the Overview, and the overlay boxes on a page image), which `'unsafe-inline'` for styles allows.

## 9. Progress bar and stepper (added with the Processing screen)

Both are in `components/Progress.tsx`; the styles are at the end of `styles/components.css`.

### `ProgressBar`

| Rule | Detail |
|---|---|
| What it is | A track (`--neutral-bg`) with one fill in teal. One hue: the length is the share done. 8px high; 14px (`large`) for the one headline bar of a job. |
| Semantics | `role="progressbar"`, `aria-label` naming the job or stage, `aria-valuemin` 0, `aria-valuemax` 100, `aria-valuenow` and `aria-valuetext` ("47.5%"). |
| No count | When the server gives no count the bar has **no** `aria-valuenow`, `aria-valuetext="no count"`, and shows a block that moves from side to side. It is never drawn at 0%. Reduced motion stops the movement. |
| Tones | Default teal. `bad` (red) when the job is stalled or failed. `waiting` (dashed outline, empty) for a queued job. No other colour. |
| Always with words | A bar never stands alone: beside it is the percentage as text and a line saying what is counted ("212 of 446 pages (47.5%)", "Waiting in the queue, place 2", "no count for this stage"). |

`JobProgress` is the short form for a table cell or a panel: percentage, bar, one line of words, and the
stalled sentence in red when it applies.

Do: label which number a bar shows ("of the whole job" against the count of the stage). Do not: turn the time
left into a bar or a countdown; it is an estimate for the current stage only and is written as "about 12 min 10 s (estimate)".

### `Stepper`

An ordered list (`<ol>` with a name) of the stages of a job, as cards that wrap.

| State | Mark | Edge | Words |
|---|---|---|---|
| done | tick | green | "done · 41 s" |
| warn | warning sign | amber | "done, with a warning" and the message |
| running | spinner | teal, tinted ground, `aria-current="step"` | "running now" |
| waiting | hollow dot | grey, muted label | "not started yet" |
| failed | cross | red, red ground | "failed" and the message |
| blocked | warning sign | amber | "did not start" and the message |

The state is always written in words under the label; the mark and the colour repeat it. The seconds are those
the server recorded for the stage.

### Side-bar count

`.nav-badge`: a small brass lozenge at the right of a side-bar item with a number and hidden words ("2 running
or queued"). Shown only when the number is above zero. In the folded side bar it sits on the corner of the icon.
