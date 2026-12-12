import { useMutation, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import { citation, PAGE_NOT_RECORDED, pagePath } from "../lib/format";
import { useToast } from "./Toast";

// ---------------------------------------------------------------- states
export function Loading({ what = "Loading", lines = 0 }: { what?: string; lines?: number }) {
  return (
    <div>
      <p className="state state-loading" role="status" aria-live="polite">
        <span className="spinner" aria-hidden="true" /> {what}…
      </p>
      {lines > 0 && <Skeleton lines={lines} />}
    </div>
  );
}

/** Grey bars in the place where content is about to appear. Decorative: the words are in the status line. */
export function Skeleton({ lines = 4, tiles = false }: { lines?: number; tiles?: boolean }) {
  return (
    <div className={`skeleton${tiles ? " skeleton-tiles" : ""}`} aria-hidden="true">
      {Array.from({ length: lines }, (_, n) => (
        <span key={n} className="skeleton-line" />
      ))}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="state state-empty">{children}</p>;
}

/** Shows the server's own reason. When a database rule refused the write, the rule is named. */
export function ErrorNote({ error, title }: { error: unknown; title?: string }) {
  if (!error) return null;
  const api = error instanceof ApiError ? error : null;
  const detail = api ? api.detail : error instanceof Error ? error.message : "Something went wrong.";
  return (
    <div className="error-note" role="alert">
      {title && <strong className="error-title">{title}</strong>}
      <p className="error-detail">{detail}</p>
      {api?.rule && (
        <p className="error-rule">
          Rule: <code>{api.rule}</code>
        </p>
      )}
      {api?.requestId && <p className="error-ref">Reference for the administrator: {api.requestId}</p>}
      {api?.status === 403 && !api.rule && <p className="error-ref">Your sign-in does not allow this action.</p>}
    </div>
  );
}

export function QueryView<T>({
  query,
  what,
  isEmpty,
  empty,
  children,
}: {
  query: UseQueryResult<T>;
  what?: string;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <Loading what={what ? `Loading ${what}` : "Loading"} lines={4} />;
  if (query.isError) {
    return (
      <div>
        <ErrorNote error={query.error} title={what ? `Could not load ${what}.` : "Could not load."} />
        <button type="button" className="btn" onClick={() => void query.refetch()}>
          Try again
        </button>
      </div>
    );
  }
  if (isEmpty?.(query.data)) return <Empty>{empty ?? "Nothing recorded."}</Empty>;
  return <>{children(query.data)}</>;
}

/**
 * A write: on success every cached read is refreshed, so no screen shows a stale value. `saved` is the short
 * message shown once the server has accepted the write; a refusal is shown by the caller beside the control.
 */
export function useWrite<A, R>(fn: (arg: A) => Promise<R>, onDone?: (result: R, arg: A) => void, saved?: string) {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation<R, unknown, A>({
    mutationFn: fn,
    onSuccess: async (result, arg) => {
      await queryClient.invalidateQueries();
      if (saved) toast(saved);
      onDone?.(result, arg);
    },
  });
}

// ---------------------------------------------------------------- small pieces
export type Tone = "ok" | "warn" | "bad" | "info" | "neutral" | "pending" | "violet" | "ai";

export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children(id)}
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

export function Section({ title, actions, children, id }: { title: string; actions?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section className="section" id={id} aria-label={title}>
      <div className="section-head">
        <h2>{title}</h2>
        {actions && <div className="section-actions">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <button
      type="button"
      className="btn btn-small btn-quiet"
      aria-label={label}
      onClick={() => {
        void (async () => {
          try {
            await navigator.clipboard.writeText(value);
            setState("copied");
          } catch {
            setState("failed");
          }
        })();
      }}
    >
      {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : "Copy"}
    </button>
  );
}

/**
 * Every fact with a page links to the page viewer. The number is always the FILE page.
 * With no page the words "page not recorded" are shown: a page is never guessed.
 */
export function PageLink({
  caseId,
  bookId,
  page,
  end,
  fileName,
}: {
  caseId: number;
  bookId: number | null | undefined;
  page: number | null | undefined;
  end?: number | null;
  fileName?: string | null;
}) {
  if (page == null || bookId == null) {
    return <span className="muted">{fileName ? citation(fileName, null) : PAGE_NOT_RECORDED}</span>;
  }
  const range = end != null && end !== page ? `file pp. ${page}-${end}` : `file p. ${page}`;
  return (
    <Link className="page-link" to={pagePath(caseId, bookId, page)}>
      {fileName ? citation(fileName, page) : range}
      {fileName && end != null && end !== page ? ` to p. ${end}` : ""}
    </Link>
  );
}

/** Text taken from the papers, shown exactly as written (a React text node, never markup). */
export function Quote({ children }: { children: string | null | undefined }) {
  if (!children) return <span className="muted">not stated</span>;
  return <q className="quote">{children}</q>;
}

// ---------------------------------------------------------------- dialogs
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A modal dialog: the focus moves into it and cannot leave with Tab, Esc closes it, and the focus goes back to
 * where it was. With `drawer` the same dialog is drawn as a panel on the right edge, for the details of one row.
 */
export function Dialog({ title, onClose, children, wide, drawer }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean; drawer?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const box = ref.current;
    const first = box?.querySelector<HTMLElement>("[data-autofocus]") ?? box?.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? box)?.focus();
    return () => previous?.focus();
  }, []);

  function onKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.stopPropagation();
      onClose();
      return;
    }
    if (e.key !== "Tab" || !ref.current) return;
    const items = Array.from(ref.current.querySelectorAll<HTMLElement>(FOCUSABLE));
    if (items.length === 0) {
      e.preventDefault();
      return;
    }
    const first = items[0]!;
    const last = items[items.length - 1]!;
    if (e.shiftKey && (document.activeElement === first || document.activeElement === ref.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return (
    <div className={`dialog-backdrop${drawer ? " drawer-backdrop" : ""}`} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={`dialog${wide ? " dialog-wide" : ""}${drawer ? " drawer" : ""}`} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} onKeyDown={onKeyDown}>
        <div className="dialog-head">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="btn btn-small btn-quiet" onClick={onClose}>
            Close
          </button>
        </div>
        <div className="dialog-body">{children}</div>
      </div>
    </div>
  );
}

/**
 * Asks before an action that is attributed to the user (reject, decide, deactivate), with a note where
 * the API takes one. The server's refusal, if any, is shown inside the dialog.
 */
export function ActionDialog({
  title,
  children,
  noteLabel,
  noteRequired,
  noteMin = 1,
  confirmLabel,
  danger,
  onConfirm,
  onClose,
}: {
  title: string;
  children?: ReactNode;
  noteLabel?: string;
  noteRequired?: boolean;
  noteMin?: number;
  confirmLabel: string;
  danger?: boolean;
  onConfirm: (note: string | null) => Promise<unknown>;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const noteId = useId();
  const trimmed = note.trim();
  const blocked = Boolean(noteLabel && noteRequired && trimmed.length < noteMin);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (blocked || busy) return;
    setBusy(true);
    setError(null);
    onConfirm(trimmed ? trimmed : null)
      .then(() => onClose())
      .catch((err: unknown) => {
        setError(err);
        setBusy(false);
      });
  }

  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit} className="stack">
        {children}
        {noteLabel && (
          <div className="field">
            <label htmlFor={noteId}>
              {noteLabel} {noteRequired ? <span className="req">(required)</span> : <span className="muted">(optional)</span>}
            </label>
            <textarea id={noteId} data-autofocus rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
            {noteRequired && noteMin > 1 && <span className="hint">At least {noteMin} characters.</span>}
          </div>
        )}
        <ErrorNote error={error} />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className={`btn ${danger ? "btn-danger" : "btn-primary"}`} disabled={blocked || busy}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** The details of one row, in a panel on the right edge. Same keyboard behaviour as a dialog. */
export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <Dialog title={title} onClose={onClose} drawer>
      {children}
    </Dialog>
  );
}

/**
 * Asks before something that cannot be undone. The button stays disabled until the exact words are typed
 * (the name of the file or the label of the case); the same words are sent to the server, which checks them again.
 */
export function TypedConfirmDialog({
  title,
  phrase,
  what,
  confirmLabel,
  children,
  onConfirm,
  onClose,
}: {
  title: string;
  phrase: string;
  what: string;
  confirmLabel: string;
  children?: ReactNode;
  onConfirm: (typed: string) => Promise<unknown>;
  onClose: () => void;
}) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const id = useId();
  const matches = typed === phrase;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!matches || busy) return;
    setBusy(true);
    setError(null);
    onConfirm(typed)
      .then(() => onClose())
      .catch((err: unknown) => {
        setError(err);
        setBusy(false);
      });
  }

  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit} className="stack">
        {children}
        <div className="field">
          <label htmlFor={id}>
            Type {what} exactly to confirm: <code>{phrase}</code>
          </label>
          <input id={id} data-autofocus autoComplete="off" spellCheck={false} value={typed} aria-invalid={typed !== "" && !matches} onChange={(e) => setTyped(e.target.value)} />
          {typed !== "" && !matches && <span className="hint">This does not match yet. Capital letters and spaces count.</span>}
        </div>
        <ErrorNote error={error} />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-danger" disabled={!matches || busy}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
