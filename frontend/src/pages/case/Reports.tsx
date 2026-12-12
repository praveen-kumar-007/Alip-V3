import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import * as ep from "../../api/endpoints";
import type { Extent, NumberVariant, Report, SaidSheet } from "../../api/types";
import { useAuth } from "../../auth";
import { ChargeSheetsForm, emptyRow, sheetProblems, toSaid, type SheetRow } from "../../components/ChargeSheetsForm";
import { DataTable } from "../../components/DataTable";
import { Confirmed, EmptyState, Provenance, Val } from "../../components/kit";
import { useCase } from "../../components/Layout";
import { ActionDialog, Badge, Dialog, Empty, ErrorNote, Field, PageLink, Quote, Section, useWrite } from "../../components/ui";
import { formatDate, humanise, text, who } from "../../lib/format";

// ---------------------------------------------------------------- reports
export function ReportsSection() {
  const { caseId, caseData } = useCase();
  const { canWrite } = useAuth();
  const [adding, setAdding] = useState(false);
  const [saying, setSaying] = useState(false);
  return (
    <Section
      title="Reports (charge sheets) and their boundaries"
      actions={
        canWrite &&
        caseData.books.length > 0 && (
          <span className="row row-tight">
            <button type="button" className="btn btn-primary" onClick={() => setSaying(true)}>
              Charge sheets in a file
            </button>
            <button type="button" className="btn" onClick={() => setAdding(true)}>
              Add report by hand
            </button>
          </span>
        )
      }
    >
      <p className="muted">Each report (charge sheet) found in the files, and the pages where it starts and ends. A boundary is a suggestion until a person confirms it.</p>
      {caseData.reports.length === 0 ? (
        <EmptyState icon="pages" title="No report has been found or entered yet">
          <p>Reports appear here after a charge sheet has been uploaded and read. A reviewer can also add one by hand.</p>
        </EmptyState>
      ) : (
        caseData.reports.map((r) => <ReportCard key={r.id} caseId={caseId} report={r} />)
      )}
      {adding && <AddReport onClose={() => setAdding(false)} />}
      {saying && <SayChargeSheets onClose={() => setSaying(false)} />}
    </Section>
  );
}

function ReportCard({ caseId, report }: { caseId: number; report: Report }) {
  return (
    <article className="card" aria-label={`Report ${report.label}`}>
      <h3>
        {report.label} <Badge tone="info">{report.report_type}</Badge> {report.known_from_summary_only && <Badge tone="warn">known from a summary only</Badge>}
      </h3>
      <dl className="facts">
        <div>
          <dt>Report number</dt>
          <dd>{text(report.report_no)}</dd>
        </div>
        <div>
          <dt>Court case number</dt>
          <dd>{text(report.court_case_no ?? null)}</dd>
        </div>
        <div>
          <dt>Report date</dt>
          <dd>{formatDate(report.report_date)}</dd>
        </div>
        <div>
          <dt>FIR</dt>
          <dd>{text(report.fir_no)}</dd>
        </div>
        <div>
          <dt>Chain</dt>
          <dd>
            {report.supplements_id != null ? `supplements ${report.supplements_label ?? `report ${report.supplements_id}`}` : "supplements no earlier report"}
            {report.chain_seq != null ? ` · position ${report.chain_seq} in the chain` : ""}
          </dd>
        </div>
        <div>
          <dt>Police station / district</dt>
          <dd>
            {text(report.ps_name)} / {text(report.district)}
          </dd>
        </div>
        <div>
          <dt>Investigating officer</dt>
          <dd>{text(report.io_name)}</dd>
        </div>
        <div>
          <dt>Source</dt>
          <dd>
            <Provenance by={report.suggested_by} confirmedBy={report.confirmed_by} />
          </dd>
        </div>
      </dl>
      <h4>Where the report lies (boundaries)</h4>
      {report.extents.length === 0 ? <Empty>No boundary recorded for this report.</Empty> : report.extents.map((e) => <ExtentRow key={e.id} caseId={caseId} extent={e} />)}
      <h4>Ways the number or date is written</h4>
      <DataTable<NumberVariant>
        rows={report.number_variants}
        rowKey={(v) => v.id}
        caption={`Ways the number or date of ${report.label} is written`}
        noun="forms"
        plain
        empty="No variant recorded."
        columns={[
          { id: "kind", header: "What", value: (v) => humanise(v.kind) },
          { id: "written", header: "As written", value: (v) => v.written_form, kind: "wide", cell: (v) => <Quote>{v.written_form}</Quote> },
          { id: "norm", header: "Normalised", value: (v) => v.normalised, kind: "mono" },
          { id: "page", header: "Source page", value: (v) => v.file_page, kind: "nowrap", cell: (v) => <PageLink caseId={caseId} bookId={v.book_id} page={v.file_page} /> },
          { id: "words", header: "Words on the page", value: (v) => v.evidence_text, kind: "wide", cell: (v) => (v.evidence_text ? <Quote>{v.evidence_text}</Quote> : <Val>{null}</Val>) },
          { id: "accepted", header: "Accepted", value: (v) => v.accepted, cell: (v) => (v.accepted ? <Badge tone="ok">accepted</Badge> : <Badge tone="pending">not accepted</Badge>) },
        ]}
      />
    </article>
  );
}

function ExtentRow({ caseId, extent }: { caseId: number; extent: Extent }) {
  const { canWrite } = useAuth();
  const [start, setStart] = useState(String(extent.start_page));
  const [end, setEnd] = useState(String(extent.end_page));
  const [rejecting, setRejecting] = useState(false);
  const confirm = useWrite(() => {
    const s = Number(start);
    const e = Number(end);
    return ep.confirmBoundary(extent.id, { ...(s !== extent.start_page ? { start_page: s } : {}), ...(e !== extent.end_page ? { end_page: e } : {}) });
  });
  const reject = useWrite((reason: string | null) => ep.rejectBoundary(extent.id, reason));
  const okPages = Number.isInteger(Number(start)) && Number.isInteger(Number(end)) && Number(start) >= 1 && Number(end) >= Number(start);

  return (
    <div className="extent">
      <p>
        <strong>{extent.file_name}</strong>, <PageLink caseId={caseId} bookId={extent.book_id} page={extent.start_page} end={extent.end_page} />{" "}
        <Confirmed by={extent.confirmed_by} />{" "}
        <span className="muted">
          suggested by {who(extent.suggested_by, "not stated")} · score {text(extent.score)}
        </span>
      </p>
      <dl className="facts">
        <div>
          <dt>Start: {text(extent.start_signal)}</dt>
          <dd>
            <Quote>{extent.start_evidence_text}</Quote> <PageLink caseId={caseId} bookId={extent.book_id} page={extent.start_evidence_page} />
          </dd>
        </div>
        <div>
          <dt>End: {text(extent.end_signal)}</dt>
          <dd>
            <Quote>{extent.end_evidence_text}</Quote> <PageLink caseId={caseId} bookId={extent.book_id} page={extent.end_evidence_page} />
          </dd>
        </div>
      </dl>
      {canWrite && (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            if (okPages) confirm.mutate(undefined);
          }}
        >
          <Field label="Starts at FILE page">{(id) => <input id={id} className="input-num" type="number" min={1} value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
          <Field label="Ends at FILE page">{(id) => <input id={id} className="input-num" type="number" min={1} value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
          <button type="submit" className="btn btn-primary" disabled={confirm.isPending || !okPages}>
            {extent.confirmed_by ? "Confirm again with these pages" : "Confirm boundary"}
          </button>
          <button type="button" className="btn btn-danger" onClick={() => setRejecting(true)}>
            Reject
          </button>
        </form>
      )}
      <ErrorNote error={confirm.error} title="The boundary was not confirmed." />
      {rejecting && (
        <ActionDialog
          title="Reject this report boundary"
          noteLabel="Reason"
          confirmLabel="Reject boundary"
          danger
          onConfirm={(note) => reject.mutateAsync(note)}
          onClose={() => setRejecting(false)}
        >
          <p>
            The suggested boundary ({extent.file_name}, file pp. {extent.start_page}-{extent.end_page}) is removed and the rejection is recorded in your name.
          </p>
        </ActionDialog>
      )}
    </div>
  );
}

/** A person says which charge sheets a file holds (D-48). What was read already moves to the right one; nothing is read again. */
function SayChargeSheets({ onClose }: { onClose: () => void }) {
  const { caseData } = useCase();
  const files = caseData.books.filter((b) => b.kind === "chargesheet");
  const [bookId, setBookId] = useState<number | null>(files[0]?.id ?? null);
  return (
    <Dialog title="Charge sheets in a file" onClose={onClose} wide>
      <div className="stack">
        <p>
          Say which charge sheets this file holds and on which pages. The accused, witnesses, sections and papers already read from it move to the charge sheet their page belongs to.{" "}
          <strong>Nothing is read again and nothing is charged.</strong>
        </p>
        <Field label="File">
          {(id) => (
            <select id={id} value={bookId ?? ""} onChange={(e) => setBookId(Number(e.target.value))}>
              {files.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.file_name} ({b.page_count} pages)
                </option>
              ))}
            </select>
          )}
        </Field>
        {bookId != null && <SayForFile key={bookId} bookId={bookId} onClose={onClose} />}
      </div>
    </Dialog>
  );
}

function SayForFile({ bookId, onClose }: { bookId: number; onClose: () => void }) {
  const { caseData } = useCase();
  const now = useQuery({ queryKey: ["book-charge-sheets", bookId], queryFn: () => ep.chargeSheetsOf(bookId) });
  const [rows, setRows] = useState<SheetRow[] | null>(null);
  const [tried, setTried] = useState(false);
  const save = useWrite((said: SaidSheet[]) => ep.sayChargeSheets(bookId, said), onClose, "The charge sheets of the file were recorded");
  if (!now.data) return now.error ? <ErrorNote error={now.error} title="Could not read what the file is under now." /> : <p className="muted">Reading…</p>;
  const from = now.data.charge_sheets.map(
    (c): SheetRow => ({
      name: c.name, kind: c.kind === "supplementary" || c.kind === "further" ? c.kind : "original", report_date: c.report_date ?? "", fir_no: c.fir_no && c.fir_no !== "[not stated]" ? c.fir_no : "",
      start_page: String(c.start_page ?? ""), end_page: String(c.end_page ?? ""),
    }),
  );
  const shown = rows ?? (from.length > 0 ? from : [emptyRow("original")]);
  const problems = sheetProblems(shown, now.data.page_count);
  return (
    <>
      <ChargeSheetsForm rows={shown} onChange={setRows} known={caseData.reports.map((r) => r.label)} disabled={save.isPending} />
      {tried && problems.length > 0 && (
        <ul className="error-inline" role="alert">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      <ErrorNote error={save.error} title="It was not recorded." />
      <div className="row row-end">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={save.isPending}
          onClick={() => {
            setTried(true);
            if (problems.length === 0) save.mutate(toSaid(shown));
          }}
        >
          {save.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </>
  );
}

/** The values the database accepts (CHECK on charge_sheet.report_type in 0001_core.sql). */
const REPORT_TYPES = ["original", "supplementary", "further", "closure_A", "closure_B", "closure_C", "other"];

function AddReport({ onClose }: { onClose: () => void }) {
  const { caseId, caseData } = useCase();
  const [bookId, setBookId] = useState(String(caseData.books[0]?.id ?? ""));
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [label, setLabel] = useState("");
  const [firNo, setFirNo] = useState("");
  const [type, setType] = useState("original");
  const [reportNo, setReportNo] = useState("");
  const [reportDate, setReportDate] = useState("");
  const [supplements, setSupplements] = useState("");
  const [summaryOnly, setSummaryOnly] = useState(false);
  const add = useWrite((body: ep.ReportInput) => ep.addReport(caseId, body), onClose);
  const book = caseData.books.find((b) => String(b.id) === bookId);
  const ready = book && Number(start) >= 1 && Number(end) >= Number(start) && label.trim().length >= 2 && firNo.trim().length >= 1;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!ready || !book) return;
    add.mutate({
      book_id: book.id,
      start_page: Number(start),
      end_page: Number(end),
      label: label.trim(),
      fir_no: firNo.trim(),
      report_type: type.trim(),
      report_no: reportNo.trim() || null,
      report_date: reportDate || null,
      supplements_id: supplements ? Number(supplements) : null,
      known_from_summary_only: summaryOnly,
    });
  }

  return (
    <Dialog title="Add report by hand" onClose={onClose} wide>
      <form className="stack" onSubmit={submit}>
        <p className="muted">Enter what the paper says. The report and its boundary are recorded as entered and confirmed by you.</p>
        <div className="form-grid">
          <Field label="File">
            {(id) => (
              <select id={id} value={bookId} onChange={(e) => setBookId(e.target.value)}>
                {caseData.books.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.file_name} ({b.page_count} pages)
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Starts at FILE page">
            {(id) => <input id={id} type="number" min={1} max={book?.page_count} required value={start} onChange={(e) => setStart(e.target.value)} />}
          </Field>
          <Field label="Ends at FILE page">
            {(id) => <input id={id} type="number" min={1} max={book?.page_count} required value={end} onChange={(e) => setEnd(e.target.value)} />}
          </Field>
          <Field label="Label" hint="A short name for the report, 2 to 80 characters.">
            {(id) => <input id={id} required minLength={2} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />}
          </Field>
          <Field label="FIR number, as written">{(id) => <input id={id} required maxLength={80} value={firNo} onChange={(e) => setFirNo(e.target.value)} />}</Field>
          <Field label="Report type">
            {(id) => (
              <select id={id} value={type} onChange={(e) => setType(e.target.value)}>
                {REPORT_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {humanise(t)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Report number (optional)">{(id) => <input id={id} maxLength={40} value={reportNo} onChange={(e) => setReportNo(e.target.value)} />}</Field>
          <Field label="Report date (optional)">{(id) => <input id={id} type="date" value={reportDate} onChange={(e) => setReportDate(e.target.value)} />}</Field>
          <Field label="Supplements the report (optional)">
            {(id) => (
              <select id={id} value={supplements} onChange={(e) => setSupplements(e.target.value)}>
                <option value="">none</option>
                {caseData.reports.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <label className="check">
          <input type="checkbox" checked={summaryOnly} onChange={(e) => setSummaryOnly(e.target.checked)} /> Known from a summary only (the report itself is not in the file)
        </label>
        <ErrorNote error={add.error} title="The report was not added." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!ready || add.isPending}>
            {add.isPending ? "Adding…" : "Add report"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

