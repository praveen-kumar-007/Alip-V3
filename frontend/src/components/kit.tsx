/** Small building blocks used on every screen. Each has one look; screens do not restyle them. */
import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { sourceOf } from "../lib/format";
import { Icon, type IconName } from "./icons";
import { Badge } from "./ui";

// ---------------------------------------------------------------- page header
export function PageHeader({
  title,
  sub,
  actions,
  back,
}: {
  title: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  back?: { to: string; label: string };
}) {
  return (
    <header className="page-head">
      <div className="page-head-text">
        {back && (
          <Link className="back-link" to={back.to}>
            <Icon name="chevronLeft" /> {back.label}
          </Link>
        )}
        <h1>{title}</h1>
        {sub && <p className="page-sub">{sub}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

// ---------------------------------------------------------------- KPI tile
export function Kpi({
  label,
  value,
  hint,
  tone,
  to,
  icon,
}: {
  label: string;
  value: number | string;
  hint?: ReactNode;
  tone?: "ok" | "warn" | "bad";
  to?: string;
  icon?: IconName;
}) {
  const body = (
    <>
      <span className="kpi-label">
        {icon && <Icon name={icon} />}
        {label}
      </span>
      <span className="kpi-value">{typeof value === "number" ? value.toLocaleString("en-IN") : value}</span>
      {hint && <span className="kpi-hint">{hint}</span>}
    </>
  );
  const cls = `kpi${tone ? ` kpi-${tone}` : ""}`;
  return to ? (
    <Link className={cls} to={to}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

// ---------------------------------------------------------------- empty state
export function EmptyState({ icon = "inbox", title, children, actions }: { icon?: IconName; title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="empty-state">
      <Icon name={icon} />
      <h2>{title}</h2>
      {children}
      {actions && <div className="empty-state-actions">{actions}</div>}
    </div>
  );
}

// ---------------------------------------------------------------- an empty value
/** A value the record does not state. Shown as a muted dash; a screen reader hears "not stated". Never "null". */
export function Dash() {
  return (
    <span className="dash">
      <span aria-hidden="true">—</span>
      <span className="sr-only">not stated</span>
    </span>
  );
}

/** A value or, when it is empty, the dash. */
export function Val({ children }: { children: string | number | null | undefined }) {
  return children === null || children === undefined || children === "" ? <Dash /> : <>{children}</>;
}

// ---------------------------------------------------------------- provenance
/**
 * Who or what wrote a row, and whether a person has confirmed it. Three sources are told apart in words:
 * an exact rule, the language model, a named person. A row nobody confirmed says so.
 */
export function Source({ by }: { by: string | null | undefined }) {
  const src = sourceOf(by);
  if (!src) return <Dash />;
  if (src.kind === "rule")
    return (
      <Badge tone="neutral" title={`Written by the exact rule “${src.detail}”`}>
        <Icon name="rule" /> Rule
      </Badge>
    );
  if (src.kind === "model")
    return (
      <Badge tone="ai" title={`Suggested by the language model (${src.detail}). A suggestion until a person confirms it.`}>
        <Icon name="model" /> Language model
      </Badge>
    );
  return (
    <Badge tone="info" title={`Entered by ${src.detail}`}>
      <Icon name="person" /> {src.detail}
    </Badge>
  );
}

export function Confirmed({ by }: { by: string | null | undefined }) {
  return by ? (
    <Badge tone="ok" title={`Confirmed by ${by}`}>
      <Icon name="check" /> {by}
    </Badge>
  ) : (
    <Badge tone="pending">not confirmed</Badge>
  );
}

/** The state of a label (D-31). A person's name with a tick = that person confirmed it. "Accepted automatically" = the
 *  machine made it and no check found anything against it. "Needs a person" = a check did; the reason is shown. */
export function Review({ state, by, reasons }: { state: "confirmed" | "auto" | "needs_person" | undefined; by: string | null | undefined; reasons?: string[] | null }) {
  if (by || state === "confirmed") return <Confirmed by={by ?? "a person"} />;
  if (state === "needs_person")
    return (
      <span>
        <Badge tone="warn" title="A check found something against this label. Open the page, then confirm or correct it.">
          <Icon name="alert" /> needs a person
        </Badge>
        {(reasons ?? []).slice(0, 2).map((r) => (
          <span key={r} className="cell-sub">
            {r}
          </span>
        ))}
      </span>
    );
  if (state === "auto")
    return (
      <Badge tone="ok" title="Made by the machine. No check found anything against it, so it is accepted without a person. You can still correct it.">
        accepted automatically
      </Badge>
    );
  return <Confirmed by={by} />;
}

export function Provenance({ by, confirmedBy }: { by: string | null | undefined; confirmedBy: string | null | undefined }) {
  return (
    <span className="prov">
      <Source by={by} />
      <Confirmed by={confirmedBy} />
    </span>
  );
}

// ---------------------------------------------------------------- search box
export function SearchInput({ value, onChange, label, placeholder }: { value: string; onChange: (v: string) => void; label: string; placeholder?: string }) {
  return (
    <span className="search-input">
      <Icon name="search" />
      <input type="search" aria-label={label} placeholder={placeholder ?? label} value={value} onChange={(e) => onChange(e.target.value)} />
    </span>
  );
}

/** The filters that are switched on, each with a button that switches it off, and one "Clear all". */
export function FilterChips({ chips, onClear }: { chips: { label: string; onRemove: () => void }[]; onClear: () => void }) {
  if (chips.length === 0) return null;
  return (
    <div className="filter-chips" aria-label="Filters in use">
      {chips.map((c) => (
        <span key={c.label} className="filter-chip">
          {c.label}
          <button type="button" aria-label={`Remove the filter ${c.label}`} onClick={c.onRemove}>
            <Icon name="close" />
          </button>
        </span>
      ))}
      <button type="button" className="btn btn-small btn-quiet" onClick={onClear}>
        Clear all
      </button>
    </div>
  );
}

// ---------------------------------------------------------------- tabs
export interface TabDef<K extends string> {
  id: K;
  label: string;
  count?: number;
}

/** Tabs that change what is shown below them. Left and right arrows move between tabs; Home and End jump. */
export function Tabs<K extends string>({ tabs, active, onChange, label }: { tabs: TabDef<K>[]; active: K; onChange: (id: K) => void; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const base = useId();

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const index = tabs.findIndex((t) => t.id === active);
    let next = index;
    if (e.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    else return;
    e.preventDefault();
    const tab = tabs[next];
    if (!tab) return;
    onChange(tab.id);
    ref.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
  }

  return (
    <div className="tabs" role="tablist" aria-label={label} ref={ref} onKeyDown={onKeyDown}>
      {tabs.map((t) => (
        <button
          key={t.id}
          id={`${base}-${t.id}`}
          type="button"
          role="tab"
          aria-selected={t.id === active}
          tabIndex={t.id === active ? 0 : -1}
          className={t.id === active ? "tab active" : "tab"}
          onClick={() => onChange(t.id)}
        >
          {t.label}
          {t.count !== undefined && (
            <>
              {" "}
              <span className="tab-count">{t.count}</span>
            </>
          )}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- pagination
export const PAGE_SIZES = [10, 25, 50, 100];

export function Pagination({
  page,
  pageSize,
  total,
  onPage,
  onPageSize,
  noun = "rows",
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
  onPageSize?: (size: number) => void;
  noun?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  const sizeId = useId();
  return (
    <nav className="pagination" aria-label="Pages of the table">
      <span className="tnum" role="status">
        {from}–{to} of {total} {total === 1 && noun.endsWith("s") && !noun.includes(" ") ? noun.slice(0, -1) : noun}
      </span>
      <span className="pagination-pages">
        {onPageSize && (
          <>
            <label htmlFor={sizeId}>Rows per page</label>
            <select id={sizeId} value={pageSize} onChange={(e) => onPageSize(Number(e.target.value))}>
              {PAGE_SIZES.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </>
        )}
        <button type="button" className="btn btn-small" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <Icon name="chevronLeft" /> Previous
        </button>
        <span className="tnum">
          Page {page} of {pages}
        </span>
        <button type="button" className="btn btn-small" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          Next <Icon name="chevronRight" />
        </button>
      </span>
    </nav>
  );
}
