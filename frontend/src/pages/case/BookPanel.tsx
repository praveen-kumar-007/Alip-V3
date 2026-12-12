import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import * as ep from "../../api/endpoints";
import type { BookSummary, IndexRow, OffsetRun, VerifyFile } from "../../api/types";
import { useAuth } from "../../auth";
import { DataTable, type Column } from "../../components/DataTable";
import { Icon } from "../../components/icons";
import { Dash, Provenance, Tabs, Val } from "../../components/kit";
import { isLive, JobProgress, phaseWords, useProcessing } from "../../components/Progress";
import { useToast } from "../../components/Toast";
import { ActionDialog, Badge, CopyButton, ErrorNote, PageLink, QueryView, TypedConfirmDialog, useWrite } from "../../components/ui";
import { formatBytes, formatDate, formatDateTime, humanise, shortHash, text } from "../../lib/format";
import { fileStateLabel } from "../Overview";

export function stateTone(state: string) {
  return state === "finished" ? "ok" : state === "failed" ? "bad" : state === "processing" || state === "uploaded" ? "info" : "warn";
}

type Pane = "coverage" | "index" | "runs";

/** Everything about one uploaded file: its fingerprint, what is left before it can be finished, and the actions on it. */
export function BookPanel({ caseId, book }: { caseId: number; book: BookSummary }) {
  const { canWrite, isAdmin } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const detail = useQuery({ queryKey: ["book", book.id], queryFn: () => ep.getBook(book.id) });
  const [verified, setVerified] = useState<VerifyFile | null>(null);
  const [reopening, setReopening] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [queued, setQueued] = useState<number | null>(null);
  const [pane, setPane] = useState<Pane>("coverage");
  // a job for this file that is queued or running: the server refuses "continue" and "finish" meanwhile
  const working = useProcessing().data?.jobs.find((j) => j.book_id === book.id && isLive(j));
  const cont = useWrite(() => ep.continueBook(book.id), (r) => setQueued(r.job_id), "Processing queued");
  const finish = useWrite(() => ep.finishBook(book.id), undefined, "File marked finished");
  const verify = useWrite(() => ep.verifyFile(book.id), setVerified);
  const reopen = useWrite((reason: string) => ep.reopenBook(book.id, reason), undefined, "File reopened");

  const indexColumns: Column<IndexRow>[] = [
    { id: "serial", header: "Serial", value: (r) => r.serial_no, kind: "nowrap" },
    { id: "particulars", header: "Particulars, as written", value: (r) => r.particulars, kind: "wide" },
    {
      id: "printed",
      header: "Printed page",
      value: (r) => r.printed_page ?? r.printed_page_raw,
      cell: (r) => (r.printed_page != null ? `printed ${r.printed_page}` : r.printed_page_raw ? `printed “${r.printed_page_raw}” (not resolved)` : <Dash />),
    },
    {
      id: "file",
      header: "File page",
      value: (r) => r.file_page,
      kind: "nowrap",
      cell: (r) => (
        <>
          <PageLink caseId={caseId} bookId={book.id} page={r.file_page} />
          {r.resolved_by && <span className="cell-sub">via {humanise(r.resolved_by)}</span>}
        </>
      ),
    },
    { id: "anomaly", header: "Anomaly", value: (r) => r.anomaly, cell: (r) => (r.anomaly ? <Badge tone="warn">{r.anomaly}</Badge> : <Dash />) },
    { id: "read", header: "Read on", value: (r) => r.index_file_page, kind: "nowrap", cell: (r) => <PageLink caseId={caseId} bookId={book.id} page={r.index_file_page} /> },
    { id: "source", header: "Source", value: (r) => r.suggested_by, cell: (r) => <Provenance by={r.suggested_by} confirmedBy={r.confirmed_by} /> },
  ];
  const runColumns: Column<OffsetRun>[] = [
    { id: "file", header: "File pages", value: (r) => r.from_file_page, kind: "nowrap", cell: (r) => <PageLink caseId={caseId} bookId={book.id} page={r.from_file_page} end={r.to_file_page} /> },
    { id: "printed", header: "Printed pages", value: (r) => r.from_printed, cell: (r) => (r.from_printed != null ? `printed ${r.from_printed} to ${text(r.to_printed)}` : <Dash />) },
    { id: "offset", header: "Offset (printed minus file)", value: (r) => r.page_offset, align: "right" },
    { id: "pages", header: "Pages", value: (r) => r.pages, align: "right" },
  ];

  return (
    <article className="card book-card" aria-label={`File ${book.file_name}`}>
      <div className="card-head">
        <h3>
          {book.file_name} <Badge tone={book.kind === "chargesheet" ? "info" : "violet"}>{book.kind === "chargesheet" ? "charge sheet" : "police handover (M33)"}</Badge>{" "}
          <Badge tone={stateTone(book.state)}>state: {book.state}</Badge>
        </h3>
        <div className="row">
          <Link className="btn btn-small" to={`/cases/${caseId}/books/${book.id}/pages/1`}>
            <Icon name="pages" /> Open pages
          </Link>
          <Link className="btn btn-small" to={`/cases/${caseId}/books/${book.id}/spans`}>
            Spans
          </Link>
        </div>
      </div>
      <dl className="facts">
        <div>
          <dt>State</dt>
          <dd>{fileStateLabel(book.state)}</dd>
        </div>
        <div>
          <dt>Pages in the file</dt>
          <dd className="tnum">{book.page_count}</dd>
        </div>
        <div>
          <dt>Size</dt>
          <dd className="tnum">{formatBytes(book.size_bytes)}</dd>
        </div>
        <div>
          <dt>Fingerprint (SHA-256)</dt>
          <dd>
            <code title={book.sha256}>{shortHash(book.sha256)}</code> <CopyButton value={book.sha256} label={`Copy the full SHA-256 of ${book.file_name}`} />
          </dd>
        </div>
        <div>
          <dt>Uploaded</dt>
          <dd>
            {formatDateTime(book.uploaded_at)} by {text(book.uploaded_by)}
          </dd>
        </div>
        {book.kind === "supplementary" && (
          <>
            <div>
              <dt>Received on</dt>
              <dd>{formatDate(book.received_on)}</dd>
            </div>
            <div>
              <dt>For report</dt>
              <dd>
                <Val>{book.for_report}</Val>
              </dd>
            </div>
          </>
        )}
        {book.finished_at && (
          <div>
            <dt>Finished</dt>
            <dd>
              {formatDateTime(book.finished_at)} by {text(book.finished_by)}
            </dd>
          </div>
        )}
      </dl>

      {working && (
        <section className="working" aria-label="Progress of this file">
          <p>
            <strong>{working.status === "queued" ? "This file is waiting to be processed." : `${phaseWords(working)}.`}</strong>{" "}
            <span className="muted">“Continue processing” and “Mark finished” come back when the job ends.</span>{" "}
            <Link to="/processing">See every stage on the Processing screen</Link>
          </p>
          <JobProgress job={working} />
        </section>
      )}
      {canWrite && (
        <div className="row">
          {!working && (
            <>
              <button type="button" className="btn btn-primary" disabled={cont.isPending} onClick={() => cont.mutate(undefined)}>
                Continue processing
              </button>
              <button type="button" className="btn" disabled={finish.isPending || book.state === "finished"} onClick={() => finish.mutate(undefined)}>
                Mark finished
              </button>
            </>
          )}
          <button type="button" className="btn" disabled={verify.isPending} onClick={() => verify.mutate(undefined)}>
            {verify.isPending ? "Verifying…" : "Verify file"}
          </button>
          {isAdmin && book.state === "finished" && (
            <button type="button" className="btn" onClick={() => setReopening(true)}>
              Reopen
            </button>
          )}
          {isAdmin && (
            <button type="button" className="btn btn-danger" onClick={() => setDeleting(true)}>
              Delete this file
            </button>
          )}
        </div>
      )}
      {queued !== null && (
        <p className="notice" role="status">
          Processing queued as job {queued}. <Link to={`/cases/${caseId}?tab=jobs#job-${queued}`}>See its progress</Link>
        </p>
      )}
      <ErrorNote error={cont.error} title="Processing was not queued." />
      <ErrorNote error={finish.error} title="The file was not marked finished." />
      <ErrorNote error={verify.error} title="The file could not be verified." />
      {verified && (
        <p className="notice" role="status">
          {verified.unchanged ? (
            <Badge tone="ok">✓ unchanged</Badge>
          ) : verified.file_present ? (
            <Badge tone="bad">CHANGED: the stored file no longer matches the SHA-256 recorded at upload</Badge>
          ) : (
            <Badge tone="bad">the stored file is not present</Badge>
          )}{" "}
          Stored original re-hashed and compared with <code>{shortHash(verified.sha256)}</code>.
        </p>
      )}

      <QueryView query={detail} what="the details of this file">
        {(d) => (
          <>
            <Tabs<Pane>
              label="Details of this file"
              active={pane}
              onChange={setPane}
              tabs={[
                { id: "coverage", label: "Coverage" },
                { id: "index", label: "Index, as read", count: d.index.length },
                { id: "runs", label: "Page-number runs", count: d.offset_runs.length },
              ]}
            />
            {pane === "coverage" && (
              <>
                <p>{d.coverage.balanced ? <Badge tone="ok">✓ balanced</Badge> : <Badge tone="warn">not balanced</Badge>}</p>
                <dl className="facts facts-inline">
                  <div>
                    <dt>Pages covered by a span</dt>
                    <dd>
                      {d.coverage.pages_covered} of {d.coverage.pages_in_book}
                    </dd>
                  </div>
                  <div>
                    <dt>Confirmed by a person</dt>
                    <dd>{d.coverage.pages_confirmed}</dd>
                  </div>
                  <div>
                    <dt>Unlabelled (X99)</dt>
                    <dd>{d.coverage.pages_in_x99}</dd>
                  </div>
                  <div>
                    <dt>Labels accepted automatically</dt>
                    <dd>{d.coverage.spans_accepted_automatically ?? 0}</dd>
                  </div>
                  <div>
                    <dt>Labels that need a person</dt>
                    <dd>{d.coverage.spans_needing_person ?? d.coverage.spans_unconfirmed}</dd>
                  </div>
                </dl>
                {d.coverage.not_finished_because.length > 0 && (
                  <>
                    <h4>Left to do before this file can be finished</h4>
                    <ul className="reasons">
                      {d.coverage.not_finished_because.map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  </>
                )}
              </>
            )}
            {pane === "index" && (
              <DataTable
                rows={d.index}
                columns={indexColumns}
                rowKey={(r) => r.id}
                caption={`Index of ${book.file_name}, as read`}
                noun="index rows"
                rowClass={(r) => (r.anomaly ? "row-flag" : undefined)}
                empty="No index row was read in this file."
              />
            )}
            {pane === "runs" && (
              <DataTable
                rows={d.offset_runs}
                columns={runColumns}
                rowKey={(r) => r.from_file_page}
                caption={`Runs of printed page numbers in ${book.file_name}`}
                noun="runs"
                plain
                empty="No run of printed page numbers was read."
              />
            )}
          </>
        )}
      </QueryView>

      {deleting && (
        <TypedConfirmDialog
          title={`Delete the file “${book.file_name}”`}
          phrase={book.file_name}
          what="the file name"
          confirmLabel="Delete the file and everything read from it"
          onConfirm={(typed) =>
            ep.deleteBook(book.id, typed).then(async () => {
              await queryClient.invalidateQueries();
              toast(`${book.file_name} was deleted`);
            })
          }
          onClose={() => setDeleting(false)}
        >
          <p>
            This deletes the PDF and <strong>everything that came from it</strong>: its pages and readings, spans, report boundaries, extracted details, seized and supplied items, and the tally
            lines that rested on them. It cannot be undone.
          </p>
          <p>
            The rest of the case is then tallied again against the papers that remain. A charge sheet cannot be deleted while a supplementary upload is filed for a report that exists only in
            it: delete that supplementary upload first.
          </p>
        </TypedConfirmDialog>
      )}
      {reopening && (
        <ActionDialog title={`Reopen ${book.file_name}`} noteLabel="Reason for reopening" noteRequired noteMin={3} confirmLabel="Reopen" onConfirm={(note) => reopen.mutateAsync(note ?? "")} onClose={() => setReopening(false)}>
          <p>The file goes back to review. The reason is written to the audit log in your name.</p>
        </ActionDialog>
      )}
    </article>
  );
}
