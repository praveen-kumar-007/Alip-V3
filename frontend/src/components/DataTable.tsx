/**
 * The one table of the app. Every list of records is shown with it, so that sorting, filtering, paging,
 * empty values and keyboard use behave the same everywhere.
 *
 *  - a heading per column, in plain words; a click on a heading sorts (ascending, descending, back to the server's order)
 *  - one filter box that looks in every column, and a count of what is shown
 *  - pages of 25 rows by default; the table scrolls inside its own frame and its headings stay in view
 *  - a "Columns" menu and a compact / comfortable switch, remembered per table in this browser
 *  - an empty value is a muted dash (read out as "not stated"), never "null" or "undefined"
 */
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { readPref, writePref } from "../lib/prefs";
import { Icon } from "./icons";
import { Dash, Pagination, SearchInput } from "./kit";
import { usePopup } from "./usePopup";

export type CellValue = string | number | boolean | null | undefined;

export interface Column<T> {
  id: string;
  header: string;
  /** The plain value: used to sort, used by the filter box, and shown when `cell` is not given. */
  value?: (row: T) => CellValue;
  /** What to draw in the cell when the plain value is not enough (a link, a badge, buttons). */
  cell?: (row: T) => ReactNode;
  align?: "right";
  /** mono: ids and codes; wide: long text from the papers; medium: a phrase; nowrap: dates and page references; actions: buttons (kept in view at the right edge). */
  kind?: "mono" | "wide" | "medium" | "nowrap" | "actions";
  sortable?: boolean;
  /** Hidden until the user switches it on in the Columns menu. */
  hiddenByDefault?: boolean;
  /** Always shown: not offered in the Columns menu. */
  fixed?: boolean;
  /** The cell that names the row (drawn as a row heading). */
  rowHeader?: boolean;
}

export interface Sort {
  id: string;
  dir: "asc" | "desc";
}

export interface DataTableProps<T> {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string | number;
  /** What the table lists, for screen readers ("Cases you can open"). */
  caption: string;
  /** The word for the rows in the count: "cases", "items". */
  noun?: string;
  /** A bare table: no toolbar, no paging. For a handful of rows inside a card. */
  plain?: boolean;
  filter?: boolean;
  filterLabel?: string;
  /** Extra filters (selects, check boxes) drawn in the toolbar. */
  toolbar?: ReactNode;
  /** Rows per page; 0 shows every row. */
  pageSize?: number;
  sortable?: boolean;
  initialSort?: Sort;
  onRowClick?: (row: T) => void;
  selectedKey?: string | number | null;
  rowClass?: (row: T) => string | undefined;
  /** Shown when there is no row at all. */
  empty?: ReactNode;
  /** Name under which the chosen columns and density are remembered; also switches those two controls on. */
  prefsKey?: string;
}

interface Prefs {
  hidden?: string[];
  compact?: boolean;
  pageSize?: number;
}

export function compareValues(a: CellValue, b: CellValue): number {
  const emptyA = a === null || a === undefined || a === "";
  const emptyB = b === null || b === undefined || b === "";
  if (emptyA || emptyB) return emptyA === emptyB ? 0 : emptyA ? 1 : -1; // empty values go last
  if (typeof a === "number" && typeof b === "number") return a - b;
  if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b);
  return String(a).localeCompare(String(b), "en", { numeric: true, sensitivity: "base" });
}

function showValue(v: CellValue): ReactNode {
  if (v === null || v === undefined || v === "") return <Dash />;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

const INTERACTIVE = "a, button, input, select, textarea, label, summary";

/** "1 case", "2 cases": the plural is what the caller gives; one row drops the final s. */
export function countNoun(noun: string, n: number): string {
  return n === 1 && noun.endsWith("s") && !noun.includes(" ") ? noun.slice(0, -1) : noun;
}

export function DataTable<T>({
  rows,
  columns,
  rowKey,
  caption,
  noun = "rows",
  plain = false,
  filter = true,
  filterLabel,
  toolbar,
  pageSize = 25,
  sortable = true,
  initialSort,
  onRowClick,
  selectedKey,
  rowClass,
  empty,
  prefsKey,
}: DataTableProps<T>) {
  const saved = useMemo<Prefs>(() => (prefsKey ? readPref<Prefs>(`table.${prefsKey}`, {}) : {}), [prefsKey]);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort | null>(initialSort ?? null);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(saved.pageSize && pageSize > 0 ? saved.pageSize : pageSize);
  const [compact, setCompact] = useState(saved.compact ?? false);
  const [hidden, setHidden] = useState<Set<string>>(() => new Set(saved.hidden ?? columns.filter((c) => c.hiddenByDefault).map((c) => c.id)));
  const chooser = usePopup<HTMLDivElement>();
  const bodyRef = useRef<HTMLTableSectionElement>(null);

  function remember(next: Prefs) {
    if (prefsKey) writePref(`table.${prefsKey}`, { hidden: Array.from(hidden), compact, pageSize: size, ...next });
  }

  const visible = columns.filter((c) => c.fixed || !hidden.has(c.id));

  const filtered = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (words.length === 0) return rows;
    return rows.filter((row) => {
      const hay = columns
        .map((c) => (c.value ? c.value(row) : null))
        .filter((v) => v !== null && v !== undefined)
        .join(" \u0001 ")
        .toLowerCase();
      return words.every((w) => hay.includes(w));
    });
  }, [rows, columns, query]);

  const sorted = useMemo(() => {
    const col = sort ? columns.find((c) => c.id === sort.id) : undefined;
    if (!sort || !col?.value) return filtered;
    const get = col.value;
    const sign = sort.dir === "asc" ? 1 : -1;
    return filtered
      .map((row, index) => ({ row, index }))
      .sort((x, y) => {
        const a = get(x.row);
        const b = get(y.row);
        const emptyA = a === null || a === undefined || a === "";
        const emptyB = b === null || b === undefined || b === "";
        if (emptyA !== emptyB) return emptyA ? 1 : -1; // empty last in both directions
        return sign * compareValues(a, b) || x.index - y.index;
      })
      .map((x) => x.row);
  }, [filtered, columns, sort]);

  const paged = !plain && size > 0;
  const pages = paged ? Math.max(1, Math.ceil(sorted.length / size)) : 1;
  const current = Math.min(page, pages);
  const shown = paged ? sorted.slice((current - 1) * size, current * size) : sorted;

  const lastSelected = useRef(selectedKey);
  useEffect(() => {
    // not on the first draw: opening a screen must not move the page; only a later change of the selection does
    if (lastSelected.current === selectedKey) return;
    lastSelected.current = selectedKey;
    if (selectedKey === null || selectedKey === undefined) return;
    const row = Array.from(bodyRef.current?.rows ?? []).find((r) => r.dataset.key === String(selectedKey));
    row?.scrollIntoView?.({ block: "nearest" });
  }, [selectedKey]);

  function toggleSort(id: string) {
    setSort((s) => (s?.id !== id ? { id, dir: "asc" } : s.dir === "asc" ? { id, dir: "desc" } : null));
    setPage(1);
  }

  function toggleColumn(id: string) {
    const next = new Set(hidden);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setHidden(next);
    remember({ hidden: Array.from(next) });
  }

  function rowClick(e: MouseEvent<HTMLTableRowElement>, row: T) {
    if (!onRowClick) return;
    if (e.target instanceof Element && e.target.closest(INTERACTIVE)) return; // a link or button in the row keeps its own action
    if (window.getSelection()?.toString()) return; // the user is selecting text to copy
    onRowClick(row);
  }

  function rowKeyDown(e: KeyboardEvent<HTMLTableRowElement>, row: T) {
    if (!onRowClick || e.target !== e.currentTarget) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onRowClick(row);
    }
  }

  const choosable = columns.filter((c) => !c.fixed);
  const showToolbar = !plain && (filter || toolbar || prefsKey);
  const classes = `dt${compact ? " dt-compact" : ""}${plain ? " dt-plain" : ""}${onRowClick ? " dt-clickable" : ""}`;

  return (
    <div className={classes}>
      {showToolbar && (
        <div className="dt-toolbar">
          {filter && (
            <SearchInput
              value={query}
              onChange={(v) => {
                setQuery(v);
                setPage(1);
              }}
              label={filterLabel ?? `Filter these ${noun}`}
            />
          )}
          {toolbar}
          <span className="dt-spacer" />
          <span className="dt-count" role="status">
            {sorted.length === rows.length ? `${rows.length} ${countNoun(noun, rows.length)}` : `${sorted.length} of ${rows.length} ${countNoun(noun, rows.length)}`}
          </span>
          {prefsKey && (
            <>
              <button
                type="button"
                className="btn btn-small"
                aria-pressed={compact}
                title="Smaller rows, to see more of them at once"
                onClick={() => {
                  setCompact(!compact);
                  remember({ compact: !compact });
                }}
              >
                <Icon name="density" /> Compact rows
              </button>
              <div className="menu-wrap" ref={chooser.ref}>
                <button type="button" className="btn btn-small" aria-expanded={chooser.open} aria-haspopup="true" onClick={() => chooser.setOpen(!chooser.open)}>
                  <Icon name="columns" /> Columns
                </button>
                {chooser.open && (
                  <div className="menu" role="group" aria-label="Columns to show">
                    {choosable.map((c) => (
                      <label key={c.id} className="menu-check">
                        <input type="checkbox" checked={!hidden.has(c.id)} onChange={() => toggleColumn(c.id)} /> {c.header}
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}
      {rows.length === 0 ? (
        <div className="dt-empty">{empty ?? `No ${noun} recorded.`}</div>
      ) : sorted.length === 0 ? (
        <div className="dt-empty">
          <p>
            No {noun} match “{query}”.
          </p>
          <button type="button" className="btn btn-small" onClick={() => setQuery("")}>
            Clear the filter
          </button>
        </div>
      ) : (
        <div className="dt-scroll">
          <table className="dt-table">
            <caption className="sr-only">{caption}</caption>
            <thead>
              <tr>
                {visible.map((c) => {
                  const canSort = sortable && c.sortable !== false && Boolean(c.value);
                  const dir = sort?.id === c.id ? sort.dir : null;
                  return (
                    <th key={c.id} scope="col" className={[c.align === "right" ? "num" : "", c.kind === "actions" ? "is-actions" : ""].filter(Boolean).join(" ") || undefined} aria-sort={canSort ? (dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none") : undefined}>
                      {canSort ? (
                        <button type="button" className="dt-sort" onClick={() => toggleSort(c.id)} title={`Sort by ${c.header}`}>
                          {c.header}
                          <Icon name={dir === "asc" ? "sortUp" : dir === "desc" ? "sortDown" : "sort"} />
                        </button>
                      ) : (
                        c.header
                      )}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody ref={bodyRef}>
              {shown.map((row) => {
                const key = rowKey(row);
                const selected = selectedKey !== null && selectedKey !== undefined && key === selectedKey;
                const cls = `${selected ? "row-selected" : ""} ${rowClass?.(row) ?? ""}`.trim();
                return (
                  <tr
                    key={key}
                    data-key={key}
                    className={cls || undefined}
                    aria-selected={selectedKey !== undefined ? selected : undefined}
                    tabIndex={onRowClick ? 0 : undefined}
                    onClick={(e) => rowClick(e, row)}
                    onKeyDown={(e) => rowKeyDown(e, row)}
                  >
                    {visible.map((c) => {
                      const content = c.cell ? c.cell(row) : showValue(c.value?.(row));
                      const cellClass = [c.align === "right" ? "num" : "", c.kind ? `is-${c.kind}` : ""].filter(Boolean).join(" ") || undefined;
                      return c.rowHeader ? (
                        <th key={c.id} scope="row" className={cellClass}>
                          {content}
                        </th>
                      ) : (
                        <td key={c.id} className={cellClass}>
                          {content}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {paged && sorted.length > Math.min(size, 10) && (
        <Pagination
          page={current}
          pageSize={size}
          total={sorted.length}
          noun={noun}
          onPage={setPage}
          onPageSize={(n) => {
            setSize(n);
            setPage(1);
            remember({ pageSize: n });
          }}
        />
      )}
    </div>
  );
}
