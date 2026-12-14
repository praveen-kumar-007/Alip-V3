import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { BookSummary, Report, SegmentCode, Span, SpanInput } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Confirmed, Dash, PageHeader, Review, Source, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { ActionDialog, Badge, Dialog, Empty, ErrorNote, Field, PageLink, QueryView, Quote, Section, useWrite } from "../components/ui";
import { pagePath } from "../lib/format";
import { isTyping } from "./PageView";

export const SPAN_SHORTCUTS: { keys: string; does: string }[] = [
  { keys: "j or ↓", does: "Select the next span" },
  { keys: "k or ↑", does: "Select the previous span" },
  { keys: "c", does: "Confirm the selected span" },
  { keys: "r", does: "Delete the selected span (asks for a reason)" },
  { keys: "j", does: "Join the selected span to the paper just above it" },
  { keys: "u", does: "Take back the confirmation of the selected span (asks for a reason)" },
  { keys: "e", does: "Edit the selected span" },
  { keys: "n", does: "New span" },
  { keys: "o", does: "Open the first page of the selected span in the page viewer" },
  { keys: "?", does: "Show or hide this list" },
  { keys: "Esc", does: "Close a dialog" },
];

/** Codes grouped as the form shows them: report parts (M), supplied documents (M33…), other papers (X). */
export function groupCodes(codes: SegmentCode[]): { label: string; codes: SegmentCode[] }[] {
  return [
    { label: "M: parts of the report", codes: codes.filter((c) => c.family === "M") },
    { label: "X: other papers", codes: codes.filter((c) => c.family === "X") },
  ].filter((g) => g.codes.length > 0);
}

type Dialogs = { kind: "reject" | "unconfirm" | "edit" | "join"; span: Span; above?: Span } | { kind: "new"; start?: number; end?: number } | { kind: "help" } | null;

export function SpansPage() {
  const { caseId, caseData } = useCase();
  const { canWrite } = useAuth();
  const params = useParams();
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const bookId = Number(params.bookId);
  const book = caseData.books.find((b) => b.id === bookId);
  const spans = useQuery({ queryKey: ["book-spans", bookId], queryFn: () => ep.bookSpans(bookId), enabled: Boolean(book) });
  const codes = useQuery({ queryKey: ["segment-codes"], queryFn: ep.segmentCodes, staleTime: 600_000 });
  const coverage = useQuery({ queryKey: ["coverage", bookId], queryFn: () => ep.bookCoverage(bookId), enabled: Boolean(book) });
  const view = search.get("view") === "x99" ? "x99" : "spans";
  const filter = search.get("show") ?? "all";
  const codeFilter = search.get("code") ?? "";
  const wanted = Number(search.get("span"));
  const [selectedId, setSelectedId] = useState<number | null>(wanted || null);
  const [dialog, setDialog] = useState<Dialogs>(null);
  const confirm = useWrite((id: number) => ep.confirmSpan(id), undefined, "Span confirmed");
  const reject = useWrite((a: { id: number; note: string | null }) => ep.rejectSpan(a.id, a.note), undefined, "Span deleted");
  const join = useWrite((a: { id: number; note: string | null }) => ep.joinSpan(a.id, a.note), undefined, "Joined to the paper above");
  // the paper just above a span: a top-level span of the same file ending on the page before it
  const above = useCallback(
    (s: Span): Span | undefined =>
      s.parent_span_id == null
        ? (spans.data ?? [])
            .filter((o) => o.id !== s.id && o.parent_span_id == null && o.region === s.region && o.end_page === s.start_page - 1)
            .sort((a, b) => b.start_page - a.start_page || b.id - a.id)[0]
        : undefined,
    [spans.data],
  );
  const unconfirm = useWrite((a: { id: number; note: string | null }) => ep.unconfirmSpan(a.id, a.note));

  const shown = useMemo(() => {
    const list = spans.data ?? [];
    // "unconfirmed" is the name older links use; since D-31 it means: a check found something against the label
    const want = (s: Span) =>
      filter === "unconfirmed" || filter === "needs"
        ? !s.confirmed_by && (s.review_state ? s.review_state === "needs_person" : true)
        : filter === "auto"
          ? s.review_state === "auto"
          : filter === "x99"
            ? s.code === "X99"
            : true;
    return list.filter((s) => want(s) && (codeFilter ? s.code === codeFilter : true));
  }, [spans.data, filter, codeFilter]);
  const selected = shown.find((s) => s.id === selectedId) ?? null;

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(search);
    if (value) next.set(key, value);
    else next.delete(key);
    next.delete("span");
    setSearch(next, { replace: true });
  }

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (isTyping(e.target) || e.altKey || e.ctrlKey || e.metaKey) return;
      if (dialog) {
        if (e.key === "?" && dialog.kind === "help") setDialog(null);
        return;
      }
      if (e.key === "?") {
        e.preventDefault();
        setDialog({ kind: "help" });
        return;
      }
      if (view !== "spans") return;
      const index = shown.findIndex((s) => s.id === selectedId);
      if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = shown[Math.min(shown.length - 1, index + 1)];
        if (next) setSelectedId(next.id);
      } else if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        const prev = shown[Math.max(0, index - 1)];
        if (prev) setSelectedId(prev.id);
      } else if (e.key === "n" && canWrite) {
        e.preventDefault();
        setDialog({ kind: "new" });
      } else if (selected && e.key === "o") {
        navigate(pagePath(caseId, bookId, selected.start_page));
      } else if (selected && canWrite) {
        if (e.key === "c" && !selected.confirmed_by) confirm.mutate(selected.id);
        if (e.key === "r") setDialog({ kind: "reject", span: selected });
        if (e.key === "j" && above(selected)) setDialog({ kind: "join", span: selected, above: above(selected) });
        if (e.key === "u" && selected.confirmed_by) setDialog({ kind: "unconfirm", span: selected });
        if (e.key === "e") setDialog({ kind: "edit", span: selected });
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dialog, view, shown, selectedId, selected, canWrite, confirm, navigate, caseId, bookId, above]);

  if (!book) return <Empty>This case has no file with that number.</Empty>;
  const usedCodes = Array.from(new Set((spans.data ?? []).map((s) => s.code))).sort();
  const columns: Column<Span>[] = [
    {
      id: "pages",
      header: "File pages",
      value: (s) => s.start_page,
      kind: "nowrap",
      fixed: true,
      cell: (s) => (
        <>
          <PageLink caseId={caseId} bookId={bookId} page={s.start_page} end={s.end_page} />
          {s.parent_span_id != null && <span className="cell-sub">inside span {s.parent_span_id}</span>}
        </>
      ),
    },
    {
      id: "code",
      header: "Code and kind of paper",
      value: (s) => `${s.code} ${s.code_name}`,
      rowHeader: true,
      fixed: true,
      cell: (s) => (
        <>
          <span className="code">{s.code}</span> {s.code_name}
        </>
      ),
    },
    { id: "region", header: "Part of the page", value: (s) => (s.region === "full" ? "full page" : s.region) },
    { id: "report", header: "Report", value: (s) => s.report_label },
    { id: "source", header: "Suggested by", value: (s) => s.suggested_by, cell: (s) => <Source by={s.suggested_by} /> },
    {
      id: "why",
      header: "Why (rule and words found)",
      kind: "wide",
      value: (s) => [s.rule_name, s.evidence_text, s.note].filter(Boolean).join(" ") || null,
      cell: (s) =>
        !s.rule_name && !s.evidence_text && !s.note ? (
          <Dash />
        ) : (
          <>
            {s.rule_name && <code>{s.rule_name}</code>}
            {s.evidence_text && (
              <div>
                <Quote>{s.evidence_text}</Quote> <PageLink caseId={caseId} bookId={bookId} page={s.evidence_page} />
              </div>
            )}
            {s.note && <span className="cell-sub">note: {s.note}</span>}
          </>
        ),
    },
    { id: "score", header: "Score", value: (s) => s.score, align: "right" },
    {
      id: "confirmed",
      header: "Checked",
      value: (s) => s.confirmed_by ?? s.review_state ?? null,
      cell: (s) => (s.review_state ? <Review state={s.review_state} by={s.confirmed_by} reasons={s.review_reasons} /> : <Confirmed by={s.confirmed_by} />),
    },
  ];
  if (canWrite) {
    columns.push({
      id: "actions",
      header: "Actions",
      kind: "actions",
      fixed: true,
      cell: (s) => (
        <span className="row row-tight">
          {!s.confirmed_by && (
            <button type="button" className="btn btn-small btn-primary" disabled={confirm.isPending} onClick={() => confirm.mutate(s.id)}>
              Confirm
            </button>
          )}
          {s.confirmed_by && (
            <button type="button" className="btn btn-small" onClick={() => setDialog({ kind: "unconfirm", span: s })}>
              Unconfirm
            </button>
          )}
          <button type="button" className="btn btn-small" onClick={() => setDialog({ kind: "edit", span: s })}>
            Edit
          </button>
          {above(s) && (
            <button type="button" className="btn btn-small" title="Make this span and the paper just above it one paper" onClick={() => setDialog({ kind: "join", span: s, above: above(s) })}>
              Join above
            </button>
          )}
          <button type="button" className="btn btn-small btn-danger" onClick={() => setDialog({ kind: "reject", span: s })}>
            Delete
          </button>
        </span>
      ),
    });
  }

  return (
    <div>
      <PageHeader
        title="Spans"
        sub="A span says: these file pages are this kind of paper, for this report. A machine suggests; a person confirms."
        actions={
          <>
            <Field label="File">
              {(id) => (
                <select id={id} value={bookId} onChange={(e) => navigate(`/cases/${caseId}/books/${e.target.value}/spans`)}>
                  {caseData.books.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.file_name} ({b.page_count} pages)
                    </option>
                  ))}
                </select>
              )}
            </Field>
            {canWrite && (
              <button type="button" className="btn btn-primary" onClick={() => setDialog({ kind: "new" })}>
                <Icon name="plus" /> New span
              </button>
            )}
            <button type="button" className="btn" aria-label="Keyboard shortcuts" title="Keyboard shortcuts" onClick={() => setDialog({ kind: "help" })}>
              ?
            </button>
          </>
        }
      />

      <Tabs<"spans" | "x99">
        label="View"
        active={view}
        onChange={(v) => setParam("view", v === "spans" ? "" : v)}
        tabs={[
          { id: "spans", label: "Spans by page", count: spans.data?.length },
          { id: "x99", label: "Unclassified pages (X99 queue)", count: coverage.data?.pages.x99.length },
        ]}
      />

      <ErrorNote error={confirm.error} title="The span was not confirmed." />

      {view === "x99" ? (
        <Section title="Pages whose only code is X99">
          <QueryView query={coverage} what="the coverage of this file">
            {(c) =>
              c.pages.x99.length === 0 ? (
                <Empty>
                  <Badge tone="ok">✓ clean</Badge> No page of this file has X99 as its only code.
                </Empty>
              ) : (
                <>
                  <p>
                    {c.pages.x99.length} page{c.pages.x99.length === 1 ? "" : "s"} still unclassified. Give each a real code; an X99 span cannot be confirmed, and the file cannot be finished while
                    any remain.
                  </p>
                  <ul className="plain-list">
                    {c.pages.x99.map((p) => (
                      <li key={p} className="row">
                        <PageLink caseId={caseId} bookId={bookId} page={p} />
                        {canWrite && (
                          <button type="button" className="btn btn-small" onClick={() => setDialog({ kind: "new", start: p, end: p })}>
                            Give this page a code
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                </>
              )
            }
          </QueryView>
          <QueryView query={coverage} what="the coverage of this file">
            {(c) => (
              <p className="muted">
                Also in this file: {c.pages.without_span.length} page{c.pages.without_span.length === 1 ? "" : "s"} with no span at all
                {c.pages.without_span.length > 0 ? ` (file pages ${c.pages.without_span.join(", ")})` : ""}. {(c.pages.needs_person ?? []).length} page
                {(c.pages.needs_person ?? []).length === 1 ? " has" : "s have"} a label that a check found something against and that waits for a person
                {(c.pages.needs_person ?? []).length > 0 && (c.pages.needs_person ?? []).length <= 40 ? ` (file pages ${(c.pages.needs_person ?? []).join(", ")})` : ""}.
                Every other label was accepted automatically.
              </p>
            )}
          </QueryView>
        </Section>
      ) : (
        <>
          <QueryView query={spans} what="the spans" isEmpty={(d) => d.length === 0} empty="This file has no span yet.">
            {() =>
              (
                <DataTable
                  rows={shown}
                  columns={columns}
                  rowKey={(s) => s.id}
                  caption={`Spans of ${book.file_name}, in page order`}
                  noun="spans"
                  filter={false}
                  toolbar={
                    <>
                    <Field label="Show">
                      {(id) => (
                        <select id={id} value={filter} onChange={(e) => setParam("show", e.target.value === "all" ? "" : e.target.value)}>
                          <option value="all">all spans</option>
                          <option value="unconfirmed">needs a person (a check found something)</option>
                          <option value="auto">accepted automatically</option>
                          <option value="x99">X99 (unclassified) only</option>
                        </select>
                      )}
                    </Field>
                    <Field label="Code">
                      {(id) => (
                        <select id={id} value={codeFilter} onChange={(e) => setParam("code", e.target.value)}>
                          <option value="">every code</option>
                          {usedCodes.map((c) => (
                            <option key={c} value={c}>
                              {c}
                            </option>
                          ))}
                        </select>
                      )}
                    </Field>
                    </>
                  }
                  sortable={false}
                  pageSize={0}
                  prefsKey="spans"
                  selectedKey={selectedId}
                  onRowClick={(s) => setSelectedId(s.id)}
                  rowClass={(s) => (s.code === "X99" ? "row-flag" : undefined)}
                  empty="No span matches these filters."
                />
              )
            }
          </QueryView>
        </>
      )}

      {dialog?.kind === "help" && (
        <Dialog title="Keyboard shortcuts on the Spans screen" onClose={() => setDialog(null)}>
          <table className="table table-dense">
            <thead>
              <tr>
                <th scope="col">Key</th>
                <th scope="col">What it does</th>
              </tr>
            </thead>
            <tbody>
              {SPAN_SHORTCUTS.map((s) => (
                <tr key={s.keys}>
                  <td>
                    <kbd>{s.keys}</kbd>
                  </td>
                  <td>{s.does}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">Shortcuts do nothing while you are typing in a box. Click a row or use j / k to select a span first.</p>
        </Dialog>
      )}
      {dialog?.kind === "reject" && (
        <ActionDialog
          title={`Delete span ${dialog.span.code}, file pp. ${dialog.span.start_page}-${dialog.span.end_page}`}
          noteLabel="Reason"
          confirmLabel="Delete span"
          danger
          onConfirm={(note) => reject.mutateAsync({ id: dialog.span.id, note })}
          onClose={() => setDialog(null)}
        >
          <p>
            The span is deleted. The pages themselves are not touched: they become unclassified unless another span covers them, so give them a new span or
            use “Join above” instead. What the span was, and why it was deleted, stay in the audit log. A span that a person’s confirmed values rest on cannot be deleted; correct it instead.
          </p>
        </ActionDialog>
      )}
      {dialog?.kind === "join" && dialog.above && (
        <ActionDialog
          title={`Join file pp. ${dialog.span.start_page}-${dialog.span.end_page} to the paper above`}
          noteLabel="Note (optional)"
          confirmLabel="Join"
          onConfirm={(note) => join.mutateAsync({ id: dialog.span.id, note })}
          onClose={() => setDialog(null)}
        >
          <p>
            File pp. {dialog.span.start_page}-{dialog.span.end_page} ({dialog.span.code}) become part of the paper above, file pp. {dialog.above.start_page}-{dialog.above.end_page} (
            {dialog.above.code}). The joined paper runs from p. {dialog.above.start_page} to p. {Math.max(dialog.span.end_page, dialog.above.end_page)}, keeps the label of the paper above,
            and is confirmed by you. Anything read from these pages moves with them; nothing is lost.
          </p>
        </ActionDialog>
      )}
      {dialog?.kind === "unconfirm" && (
        <ActionDialog
          title={`Take back the confirmation of ${dialog.span.code}, file pp. ${dialog.span.start_page}-${dialog.span.end_page}`}
          noteLabel="Reason"
          confirmLabel="Unconfirm"
          onConfirm={(note) => unconfirm.mutateAsync({ id: dialog.span.id, note })}
          onClose={() => setDialog(null)}
        >
          <p>The span goes back to “not confirmed”. The earlier confirmation stays in the audit log.</p>
        </ActionDialog>
      )}
      {(dialog?.kind === "edit" || dialog?.kind === "new") && codes.data && (
        <SpanForm
          book={book}
          reports={caseData.reports}
          codes={codes.data.codes}
          spans={spans.data ?? []}
          editing={dialog.kind === "edit" ? dialog.span : null}
          start={dialog.kind === "new" ? dialog.start : undefined}
          end={dialog.kind === "new" ? dialog.end : undefined}
          onClose={() => setDialog(null)}
        />
      )}
      {(dialog?.kind === "edit" || dialog?.kind === "new") && !codes.data && (
        <Dialog title="Span" onClose={() => setDialog(null)}>
          <QueryView query={codes} what="the segment codes">
            {() => null}
          </QueryView>
        </Dialog>
      )}
      <p className="muted small">
        Press <kbd>?</kbd> for the keyboard shortcuts. <Link to={`/cases/${caseId}/status`}>Status board</Link>
      </p>
    </div>
  );
}

function SpanForm({
  book,
  reports,
  codes,
  spans,
  editing,
  start,
  end,
  onClose,
}: {
  book: BookSummary;
  reports: Report[];
  codes: SegmentCode[];
  spans: Span[];
  editing: Span | null;
  start?: number;
  end?: number;
  onClose: () => void;
}) {
  const [code, setCode] = useState(editing?.code ?? "");
  const [from, setFrom] = useState(String(editing?.start_page ?? start ?? ""));
  const [to, setTo] = useState(String(editing?.end_page ?? end ?? ""));
  const [region, setRegion] = useState(editing?.region ?? "full");
  const [reportId, setReportId] = useState(editing?.charge_sheet_id != null ? String(editing.charge_sheet_id) : "");
  const [parentId, setParentId] = useState(editing?.parent_span_id != null ? String(editing.parent_span_id) : "");
  const [note, setNote] = useState(editing?.note ?? "");
  const [confirmNow, setConfirmNow] = useState(true);
  const save = useWrite((body: SpanInput) => (editing ? ep.updateSpan(editing.id, body) : ep.createSpan(book.id, body)), onClose, editing ? "Span corrected" : "Span created");
  const s = Number(from);
  const e = Number(to);
  const pagesOk = Number.isInteger(s) && Number.isInteger(e) && s >= 1 && e >= s && e <= book.page_count;
  const parents = spans.filter((p) => p.id !== editing?.id && (!pagesOk || (p.start_page <= s && e <= p.end_page)));

  function submit(ev: FormEvent) {
    ev.preventDefault();
    if (!pagesOk || !code) return;
    save.mutate({
      code,
      start_page: s,
      end_page: e,
      region,
      charge_sheet_id: reportId ? Number(reportId) : null,
      parent_span_id: parentId ? Number(parentId) : null,
      note: note.trim() || null,
      ...(editing ? {} : { confirm: confirmNow }),
    });
  }

  return (
    <Dialog title={editing ? `Edit span ${editing.code}, file pp. ${editing.start_page}-${editing.end_page}` : `New span in ${book.file_name}`} onClose={onClose} wide>
      <form className="stack" onSubmit={submit}>
        {editing && <p className="muted">A corrected span is confirmed in your name. The value before and after is written to the audit log.</p>}
        <div className="form-grid">
          <Field label="From FILE page" hint={`1 to ${book.page_count}`}>
            {(id) => <input id={id} data-autofocus type="number" min={1} max={book.page_count} required value={from} onChange={(ev) => setFrom(ev.target.value)} />}
          </Field>
          <Field label="To FILE page" hint={`1 to ${book.page_count}`}>
            {(id) => <input id={id} type="number" min={1} max={book.page_count} required value={to} onChange={(ev) => setTo(ev.target.value)} />}
          </Field>
          <Field label="Code">
            {(id) => (
              <select id={id} required value={code} onChange={(ev) => setCode(ev.target.value)}>
                <option value="">choose a code</option>
                {groupCodes(codes).map((g) => (
                  <optgroup key={g.label} label={g.label}>
                    {g.codes.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} {c.name}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            )}
          </Field>
          <Field label="Region of the page">
            {(id) => (
              <select id={id} value={region} onChange={(ev) => setRegion(ev.target.value)}>
                <option value="full">full page</option>
                <option value="top">top part</option>
                <option value="bottom">bottom part</option>
              </select>
            )}
          </Field>
          <Field label="Report">
            {(id) => (
              <select id={id} value={reportId} onChange={(ev) => setReportId(ev.target.value)}>
                <option value="">no report</option>
                {reports.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Inside the span (parent)" hint="Only spans that contain the chosen pages are listed.">
            {(id) => (
              <select id={id} value={parentId} onChange={(ev) => setParentId(ev.target.value)}>
                <option value="">none</option>
                {parents.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.code} file pp. {p.start_page}-{p.end_page} (span {p.id})
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <Field label="Note (optional)">{(id) => <input id={id} maxLength={500} value={note} onChange={(ev) => setNote(ev.target.value)} />}</Field>
        {!editing && (
          <label className="check">
            <input type="checkbox" checked={confirmNow} onChange={(ev) => setConfirmNow(ev.target.checked)} /> Confirm it in my name now
          </label>
        )}
        {!pagesOk && from !== "" && to !== "" && (
          <p className="error-inline" role="alert">
            The pages must lie between 1 and {book.page_count}, start before end.
          </p>
        )}
        <ErrorNote error={save.error} title="The span was not saved." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!pagesOk || !code || save.isPending}>
            {save.isPending ? "Saving…" : editing ? "Save correction" : "Create span"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
