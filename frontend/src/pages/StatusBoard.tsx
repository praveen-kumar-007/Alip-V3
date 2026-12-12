import { useQueries, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import * as ep from "../api/endpoints";
import type { BoardCell, BoardCode, BoardReport, CoverageWithPages, StatusValue } from "../api/types";
import { useAuth } from "../auth";
import { DataTable } from "../components/DataTable";
import { Dash, Kpi, PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { StatusBadge, statusLabel, TO_DECIDE } from "../components/StatusBadge";
import { StatusGrid } from "../components/StatusGrid";
import { Badge, Dialog, Empty, ErrorNote, Field, Loading, PageLink, QueryView, Section, useWrite } from "../components/ui";
import { who } from "../lib/format";

interface Open {
  code: BoardCode;
  report: BoardReport;
}

export function StatusBoardPage() {
  const { caseId, caseData } = useCase();
  const board = useQuery({ queryKey: ["status-board", caseId], queryFn: () => ep.statusBoard(caseId) });
  const codes = useQuery({ queryKey: ["segment-codes"], queryFn: ep.segmentCodes, staleTime: 600_000 });
  const [open, setOpen] = useState<Open | null>(null);

  return (
    <div>
      <PageHeader
        title="Status board"
        sub={`One cell for each required part of each report. A cell nobody has decided says “${TO_DECIDE}”. Use the arrow keys to move between cells and Enter to open one.`}
      />
      <QueryView query={board} what="the status board">
        {(b) => (
          <>
            <Section title="Counts">
              <div className="kpis">
                <Kpi label="Cells expected" value={b.expected_cells} />
                <Kpi label="Cells decided" value={b.decided_cells} tone={b.expected_cells > 0 && b.to_be_decided === 0 ? "ok" : undefined} />
                <Kpi label="Still to decide" value={b.to_be_decided} tone={b.to_be_decided > 0 ? "warn" : undefined} />
              </div>
              <p className="row">
                {Object.keys(b.counts).length === 0 ? (
                  <span className="muted">No status has been recorded yet.</span>
                ) : (
                  Object.entries(b.counts)
                    .sort(([x], [y]) => x.localeCompare(y))
                    .map(([status, n]) => (
                      <span key={status}>
                        <StatusBadge status={status} /> {n}
                      </span>
                    ))
                )}
                {b.to_be_decided > 0 && (
                  <span>
                    <StatusBadge status={null} /> {b.to_be_decided}
                  </span>
                )}
              </p>
            </Section>
            <CoveragePanel books={caseData.books.map((x) => x.id)} />
            <Section title="Board">
              {b.reports.length === 0 ? (
                <Empty>No report has been found or entered for this case, so the board has no column yet.</Empty>
              ) : b.codes.length === 0 ? (
                <Empty>The server returned no required codes.</Empty>
              ) : (
                <StatusGrid codes={b.codes} reports={b.reports} cells={b.cells} onOpen={(code, report) => setOpen({ code, report })} />
              )}
            </Section>
            {open && (
              <CellPanel
                caseId={caseId}
                code={open.code}
                report={open.report}
                cell={b.cells.find((c) => c.code === open.code.code && c.charge_sheet_id === open.report.id) ?? null}
                reports={b.reports}
                statuses={codes.data?.statuses ?? null}
                statusesError={codes.error}
                onClose={() => setOpen(null)}
              />
            )}
          </>
        )}
      </QueryView>
    </div>
  );
}

function CoveragePanel({ books }: { books: number[] }) {
  const results = useQueries({ queries: books.map((id) => ({ queryKey: ["coverage", id], queryFn: () => ep.bookCoverage(id) })) });
  return (
    <Section title="Coverage of each file">
      {books.length === 0 ? (
        <Empty>No file has been uploaded for this case yet.</Empty>
      ) : (
        <>
          {results.map((q, n) => (q.isError ? <ErrorNote key={books[n]} error={q.error} title="Could not load the coverage of a file." /> : null))}
          {results.some((q) => q.isPending) && <Loading what="Loading coverage" />}
          <DataTable<CoverageWithPages>
            rows={results.flatMap((q) => (q.data ? [q.data] : []))}
            rowKey={(c) => c.book_id}
            caption="Coverage of each file"
            noun="files"
            plain
            empty="No coverage to show yet."
            columns={[
              { id: "file", header: "File", value: (c) => c.file_name, rowHeader: true },
              { id: "pages", header: "Pages in file", value: (c) => c.pages_in_book, align: "right" },
              { id: "covered", header: "Covered by a span", value: (c) => c.pages_covered, align: "right" },
              { id: "confirmed", header: "Confirmed by a person", value: (c) => c.pages_confirmed, align: "right" },
              { id: "x99", header: "Unlabelled (X99)", value: (c) => c.pages_in_x99, align: "right" },
              { id: "balanced", header: "Balanced", value: (c) => c.balanced, cell: (c) => (c.balanced ? <Badge tone="ok">✓ yes</Badge> : <Badge tone="warn">no</Badge>) },
              {
                id: "reasons",
                header: "Left to do",
                kind: "wide",
                value: (c) => c.not_finished_because.join("; ") || null,
                cell: (c) =>
                  c.not_finished_because.length === 0 ? (
                    <Dash />
                  ) : (
                    <ul className="reasons">
                      {c.not_finished_because.map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  ),
              },
            ]}
          />
        </>
      )}
    </Section>
  );
}

function CellPanel({
  caseId,
  code,
  report,
  cell,
  reports,
  statuses,
  statusesError,
  onClose,
}: {
  caseId: number;
  code: BoardCode;
  report: BoardReport;
  cell: BoardCell | null;
  reports: BoardReport[];
  statuses: StatusValue[] | null;
  statusesError: unknown;
  onClose: () => void;
}) {
  const { canWrite } = useAuth();
  const [status, setStatus] = useState(cell?.status ?? "");
  const [other, setOther] = useState(cell?.other_charge_sheet_id != null ? String(cell.other_charge_sheet_id) : "");
  const [note, setNote] = useState(cell?.note ?? "");
  const [saved, setSaved] = useState(false);
  const save = useWrite(
    () => ep.setStatus(report.id, code.code, { status, other_charge_sheet_id: other ? Number(other) : null, note: note.trim() || null }),
    () => setSaved(true),
  );
  const rule = statuses?.find((s) => s.status === status);
  const others = reports.filter((r) => r.id !== report.id);

  function submit(e: FormEvent) {
    e.preventDefault();
    setSaved(false);
    if (status) save.mutate(undefined);
  }

  return (
    <Dialog title={`${code.code} ${code.name} · ${report.label}`} onClose={onClose} wide>
      <dl className="facts">
        <div>
          <dt>Status</dt>
          <dd>
            <StatusBadge status={cell?.status} />
          </dd>
        </div>
        <div>
          <dt>Suggested by / confirmed by</dt>
          <dd>{cell ? `${who(cell.suggested_by, "not stated")} / ${who(cell.confirmed_by)}` : "nobody has decided this cell"}</dd>
        </div>
        <div>
          <dt>Other report</dt>
          <dd>{cell?.other_charge_sheet_id != null ? (cell.other_label ?? `report ${cell.other_charge_sheet_id}`) : "none"}</dd>
        </div>
        <div>
          <dt>Note</dt>
          <dd>{cell?.note ?? "none"}</dd>
        </div>
      </dl>
      <h3>Spans of this part for this report</h3>
      {!cell?.spans?.length ? (
        <Empty>No span of {code.code} is recorded for this report.</Empty>
      ) : (
        <ul className="plain-list">
          {cell.spans.map((s) => (
            <li key={s.span_id}>
              File {s.book_id}: <PageLink caseId={caseId} bookId={s.book_id} page={s.start_page} end={s.end_page} />{" "}
              {s.confirmed ? <Badge tone="ok">confirmed</Badge> : <Badge tone="pending">not confirmed</Badge>}
            </li>
          ))}
        </ul>
      )}
      {canWrite ? (
        <form className="stack" onSubmit={submit}>
          <h3>Set the status</h3>
          {statuses === null ? (
            statusesError ? (
              <ErrorNote error={statusesError} title="Could not load the list of statuses." />
            ) : (
              <Loading what="Loading the statuses" />
            )
          ) : (
            <>
              <fieldset className="radio-set">
                <legend>Status</legend>
                {statuses.map((s) => (
                  <label key={s.status} className="check">
                    <input type="radio" name="status" value={s.status} checked={status === s.status} onChange={() => setStatus(s.status)} /> <StatusBadge status={s.status} />
                    <span className="muted small">
                      {s.needs_span === "yes" ? "needs a span" : s.needs_span === "no" ? "must have no span" : "with or without a span"}
                      {s.needs_other_cs ? " · names the other report" : ""}
                    </span>
                  </label>
                ))}
              </fieldset>
              <Field
                label={`Other report${rule?.needs_other_cs ? " (required for " + statusLabel(status) + ")" : " (optional)"}`}
                hint="The report where the paper actually lies, or the report it is not repeated from."
              >
                {(id) => (
                  <select id={id} value={other} onChange={(e) => setOther(e.target.value)}>
                    <option value="">none</option>
                    {others.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              {rule?.needs_other_cs && !other && (
                <p className="hint">
                  {statusLabel(status)} must name the other report{others.length === 0 ? "; this case has no other report to choose" : ""}. Without it the database will refuse the status
                  and its reason will be shown here.
                </p>
              )}
              <Field label="Note (optional)">{(id) => <textarea id={id} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
              <ErrorNote error={save.error} title="The status was not saved." />
              {saved && (
                <p className="notice" role="status">
                  Status saved in your name.
                </p>
              )}
              <div className="row row-end">
                <button type="button" className="btn" onClick={onClose}>
                  Close
                </button>
                <button type="submit" className="btn btn-primary" disabled={!status || save.isPending}>
                  {save.isPending ? "Saving…" : "Save status"}
                </button>
              </div>
            </>
          )}
        </form>
      ) : (
        <p className="muted">Your sign-in can read the board but not change it.</p>
      )}
    </Dialog>
  );
}
