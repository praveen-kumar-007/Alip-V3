import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { BookSummary, Check } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Dash, EmptyState, Kpi, PageHeader, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { useToast } from "../components/Toast";
import { Badge, QueryView, TypedConfirmDialog } from "../components/ui";
import { formatBytes, formatDate, formatDateTime, text } from "../lib/format";
import { BookPanel, stateTone } from "./case/BookPanel";
import { JobsSection } from "./case/Jobs";
import { ReportsSection } from "./case/Reports";
import { fileStateLabel } from "./Overview";

type Tab = "files" | "reports" | "checks" | "jobs";
const TABS: Tab[] = ["files", "reports", "checks", "jobs"];

export function CaseOverviewPage() {
  const { caseId, caseData } = useCase();
  const { canWrite, isAdmin } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [deleting, setDeleting] = useState(false);
  const checks = useQuery({ queryKey: ["checks", caseId], queryFn: () => ep.checkSummary(caseId) });
  // an old link such as /cases/1#job-12 or #jobs still lands on the jobs
  const fromHash = /^#job(s|-\d+)$/.test(location.hash) ? "jobs" : null;
  const asked = params.get("tab");
  const tab: Tab = TABS.includes(asked as Tab) ? (asked as Tab) : (fromHash ?? "files");
  const notClean = checks.data ? checks.data.checks.filter((c) => c.rows_found > 0).length : null;
  const toConfirm = caseData.reports.reduce((n, r) => n + r.extents.filter((e) => !e.confirmed_by).length, 0);
  const pages = caseData.books.reduce((n, b) => n + b.page_count, 0);
  const finished = caseData.books.filter((b) => b.state === "finished").length;

  function setTab(next: Tab) {
    const p = new URLSearchParams(params);
    if (next === "files") p.delete("tab");
    else p.set("tab", next);
    setParams(p, { replace: true });
  }

  return (
    <div>
      <PageHeader
        title="Case overview"
        sub={
          <>
            Created {formatDateTime(caseData.created_at)} by {text(caseData.created_by)}.{caseData.notes ? ` ${caseData.notes}` : ""}
          </>
        }
        actions={
          isAdmin && (
            <button type="button" className="btn btn-danger" onClick={() => setDeleting(true)}>
              Delete case
            </button>
          )
        }
      />
      <div className="kpis">
        <Kpi label="Files" value={caseData.books.length} icon="file" hint={`${finished} finished · ${pages} pages`} />
        <Kpi label="Reports found" value={caseData.reports.length} icon="pages" tone={toConfirm > 0 ? "warn" : undefined} hint={toConfirm > 0 ? `${toConfirm} boundaries to confirm` : "boundaries confirmed"} />
        <Kpi
          label="Checks"
          value={notClean === null ? "…" : notClean === 0 ? "Clean" : `${notClean} not clean`}
          icon="rule"
          tone={notClean === null ? undefined : notClean === 0 ? "ok" : "warn"}
          hint="rules the record must satisfy"
        />
      </div>

      <Tabs<Tab>
        label="Parts of the case overview"
        active={tab}
        onChange={setTab}
        tabs={[
          { id: "files", label: "Files", count: caseData.books.length },
          { id: "reports", label: "Reports and boundaries", count: caseData.reports.length },
          { id: "checks", label: "Checks", count: notClean ?? undefined },
          { id: "jobs", label: "Jobs" },
        ]}
      />
      {tab === "files" && <FilesTab caseId={caseId} books={caseData.books} canWrite={canWrite} />}
      {tab === "reports" && <ReportsSection />}
      {tab === "checks" && (
        <QueryView query={checks} what="the checks" isEmpty={(d) => d.checks.length === 0} empty="The server returned no checks.">
          {(d) => <ChecksTable checks={d.checks} clean={d.clean} />}
        </QueryView>
      )}
      {tab === "jobs" && <JobsSection caseId={caseId} />}

      {deleting && (
        <TypedConfirmDialog
          title={`Delete the case “${caseData.label}”`}
          phrase={caseData.label}
          what="the case label"
          confirmLabel="Delete the whole case"
          onConfirm={(typed) =>
            ep.deleteCase(caseId, typed).then(() => {
              toast(`The case “${caseData.label}” was deleted`);
              navigate("/cases");
            })
          }
          onClose={() => setDeleting(false)}
        >
          <p>
            This deletes the case and <strong>everything in it</strong>: every uploaded file, its pages and readings, the spans, statuses, extracted details, the seizure list, the tally, and
            the search index. It cannot be undone.
          </p>
          <p>The audit record keeps a note of what was deleted, by whom and when.</p>
        </TypedConfirmDialog>
      )}
    </div>
  );
}

function FilesTab({ caseId, books, canWrite }: { caseId: number; books: BookSummary[]; canWrite: boolean }) {
  const [selected, setSelected] = useState<number | null>(books[0]?.id ?? null);
  useEffect(() => {
    // after a delete or an upload the chosen file may be gone: fall back to the first one
    if (!books.some((b) => b.id === selected)) setSelected(books[0]?.id ?? null);
  }, [books, selected]);
  const book = books.find((b) => b.id === selected);

  if (books.length === 0) {
    return (
      <EmptyState
        icon="upload"
        title="No file has been uploaded for this case yet"
        actions={
          canWrite && (
            <Link className="btn btn-primary" to={`/cases/${caseId}/upload`}>
              <Icon name="upload" /> Upload the charge sheet
            </Link>
          )
        }
      >
        <p>Upload the charge sheet PDF. The system stores it untouched, reads every page twice and suggests where each report and each kind of paper lies.</p>
      </EmptyState>
    );
  }

  const columns: Column<BookSummary>[] = [
    { id: "file", header: "File", value: (b) => b.file_name, rowHeader: true, fixed: true },
    { id: "kind", header: "Kind", value: (b) => (b.kind === "chargesheet" ? "Charge sheet" : "Supplementary documents"), cell: (b) => <Badge tone={b.kind === "chargesheet" ? "info" : "violet"}>{b.kind === "chargesheet" ? "charge sheet" : "supplementary"}</Badge> },
    { id: "state", header: "State", value: (b) => fileStateLabel(b.state), cell: (b) => <Badge tone={stateTone(b.state)}>{fileStateLabel(b.state)}</Badge> },
    { id: "pages", header: "Pages", value: (b) => b.page_count, align: "right" },
    { id: "size", header: "Size", value: (b) => b.size_bytes, align: "right", cell: (b) => (b.size_bytes == null ? <Dash /> : formatBytes(b.size_bytes)) },
    { id: "for", header: "For report", value: (b) => b.for_report },
    { id: "received", header: "Received on", value: (b) => b.received_on, kind: "nowrap", cell: (b) => (b.received_on ? formatDate(b.received_on) : <Dash />) },
    { id: "uploaded", header: "Uploaded", value: (b) => b.uploaded_at, kind: "nowrap", cell: (b) => formatDateTime(b.uploaded_at) },
    { id: "by", header: "Uploaded by", value: (b) => b.uploaded_by },
    { id: "finished", header: "Finished", value: (b) => b.finished_at, kind: "nowrap", cell: (b) => (b.finished_at ? formatDateTime(b.finished_at) : <Dash />), hiddenByDefault: true },
    {
      id: "open",
      header: "Open",
      kind: "actions",
      fixed: true,
      cell: (b) => (
        <span className="row row-tight">
          <Link className="btn btn-small" to={`/cases/${caseId}/books/${b.id}/pages/1`}>
            Pages
          </Link>
          <Link className="btn btn-small" to={`/cases/${caseId}/books/${b.id}/spans`}>
            Spans
          </Link>
        </span>
      ),
    },
  ];

  return (
    <>
      <p className="muted">Every uploaded PDF of this case. Click a file to see its details and actions below.</p>
      <DataTable
        rows={books}
        columns={columns}
        rowKey={(b) => b.id}
        caption="Files of this case"
        noun="files"
        prefsKey="case-files"
        filter={books.length > 5}
        selectedKey={selected}
        onRowClick={(b) => setSelected(b.id)}
      />
      {book && <BookPanel key={book.id} caseId={caseId} book={book} />}
    </>
  );
}

function ChecksTable({ checks, clean }: { checks: Check[]; clean: boolean }) {
  const columns: Column<Check>[] = [
    {
      id: "result",
      header: "Result",
      value: (c) => c.rows_found,
      cell: (c) =>
        c.rows_found === 0 ? (
          <Badge tone="ok">
            <Icon name="check" /> clean
          </Badge>
        ) : (
          <Badge tone="bad">{c.rows_found} rows</Badge>
        ),
    },
    { id: "meaning", header: "What is counted", value: (c) => c.meaning, kind: "wide", rowHeader: true },
    { id: "check", header: "Name of the check", value: (c) => c.check, kind: "mono" },
    { id: "kind", header: "Kind", value: (c) => (c.core ? "core" : "added in v3") },
  ];
  return (
    <>
      <p>
        {clean ? <Badge tone="ok">✓ every check is clean</Badge> : <Badge tone="warn">not clean: {checks.filter((c) => c.rows_found > 0).length} checks still show rows</Badge>}{" "}
        <span className="muted">Each check counts the rows that break a rule. Zero means clean.</span>
      </p>
      <DataTable rows={checks} columns={columns} rowKey={(c) => c.check} caption="Checks of this case" noun="checks" pageSize={0} rowClass={(c) => (c.rows_found > 0 ? "row-flag" : undefined)} />
    </>
  );
}
