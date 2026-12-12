/**
 * The first screen after sign-in: what there is, and what is waiting for a person. Every number is a count
 * of real rows returned by GET /overview for the cases this user may open; nothing here is estimated.
 */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { Overview, OverviewCase, OverviewFile, OverviewJob } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Dash, EmptyState, Kpi, PageHeader } from "../components/kit";
import { JobProgress, useProcessing } from "../components/Progress";
import { jobTone } from "../components/StatusBadge";
import { Badge, ErrorNote, Skeleton } from "../components/ui";
import { formatDateTime, humanise, longDate } from "../lib/format";
import { CreateCase } from "./Cases";

/** Words for the states a file passes through (book.state). An unknown state is shown as the server wrote it. */
const FILE_STATES: Record<string, string> = {
  uploaded: "Uploaded, waiting to be read",
  processing: "Being read",
  review: "Waiting for review",
  finished: "Finished",
  failed: "Failed",
};

export function fileStateLabel(state: string): string {
  return FILE_STATES[state] ?? humanise(state);
}

export function OverviewPage() {
  const { user, canWrite } = useAuth();
  const overview = useQuery({ queryKey: ["overview"], queryFn: ep.overview, refetchInterval: 30_000 });
  const [creating, setCreating] = useState(false);

  return (
    <div>
      <PageHeader
        title="Overview"
        sub={
          <>
            {longDate(new Date())} · signed in as {user?.full_name} ({user?.role}). The numbers cover the cases you may open.
          </>
        }
        actions={
          <>
            <Link className="btn" to="/cases">
              <Icon name="cases" /> All cases
            </Link>
            {canWrite && (
              <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
                <Icon name="plus" /> New case
              </button>
            )}
          </>
        }
      />
      {overview.isPending ? (
        <div role="status" aria-live="polite">
          <span className="sr-only">Loading the overview…</span>
          <Skeleton lines={6} tiles />
          <Skeleton lines={5} />
        </div>
      ) : overview.isError ? (
        <div>
          <ErrorNote error={overview.error} title="Could not load the overview." />
          <button type="button" className="btn" onClick={() => void overview.refetch()}>
            Try again
          </button>
        </div>
      ) : overview.data.totals.cases === 0 ? (
        <FreshStart canWrite={canWrite} onCreate={() => setCreating(true)} model={overview.data.language_model} />
      ) : (
        <Dashboard data={overview.data} />
      )}
      {creating && <CreateCase onClose={() => setCreating(false)} />}
    </div>
  );
}

function FreshStart({ canWrite, onCreate, model }: { canWrite: boolean; onCreate: () => void; model: Overview["language_model"] }) {
  return (
    <>
      <EmptyState
        icon="cases"
        title={canWrite ? "No case yet. Start with the first one." : "No case is open to you yet"}
        actions={
          <>
            {canWrite && (
              <button type="button" className="btn btn-primary" onClick={onCreate}>
                <Icon name="plus" /> Create a case
              </button>
            )}
            <Link className="btn" to="/help">
              Read how the work goes
            </Link>
          </>
        }
      >
        {canWrite ? (
          <>
            <p>Nothing has been uploaded, so there is nothing to count. The work goes in three steps:</p>
            <ol className="steps">
              <li>
                <strong>Create a case</strong>
                <span>Give it the label your office uses for the matter.</span>
              </li>
              <li>
                <strong>Upload the charge sheet PDF</strong>
                <span>Open the case, choose Upload. Every page is read twice and labelled.</span>
              </li>
              <li>
                <strong>Review what was read</strong>
                <span>Confirm the reports, spans and statuses. The details, the seizure list and the tally follow.</span>
              </li>
            </ol>
          </>
        ) : (
          <p>A reader sees only the cases they have been added to. Ask an administrator to add you to a case.</p>
        )}
      </EmptyState>
      <div className="cols-2">
        <LanguageModelCard model={model} />
      </div>
    </>
  );
}

function Dashboard({ data }: { data: Overview }) {
  const t = data.totals;
  // With exactly one case every count belongs to it, so each line can open the right screen of that case.
  // With several cases a count spans them all: the table of files below gives the links, case by case.
  const only = t.cases === 1 ? data.recent_cases[0] : undefined;
  const to = (screen: string) => (only ? `/cases/${only.id}/${screen}` : undefined);
  const attention: { n: number; label: string; to?: string }[] = [
    // D-31: only what a check found something against waits for a person. Findings about the papers themselves
    // (a statement dated after the report, a repeated page) are for reading and are not counted as waiting.
    { n: t.open_high_issues, label: "issues that need a person (a conflict, a mismatch or a failed step)", to: to("issues") },
    { n: t.boundaries_to_confirm, label: "report boundaries to check", to: only ? `/cases/${only.id}?tab=reports` : undefined },
    { n: t.spans_to_confirm, label: "labels that need a person", to: to("spans?show=unconfirmed") },
    { n: t.pages_unlabelled, label: "spans still unlabelled (X99)", to: to("spans?show=x99") },
    { n: t.probable_matches, label: "probable tally matches to confirm or reject", to: to("register") },
  ];
  const waiting = attention.reduce((sum, a) => sum + a.n, 0);

  return (
    <>
      <div className="kpis">
        <Kpi label="Cases" value={t.cases} icon="cases" to="/cases" />
        <Kpi label="Files" value={t.files} icon="file" hint={`${t.pages.toLocaleString("en-IN")} pages`} />
        <Kpi label="Reports found" value={t.reports} icon="pages" hint="charge sheets in the files" />
        <Kpi
          label="Need a person"
          value={t.open_high_issues}
          icon="alert"
          tone={t.open_high_issues > 0 ? "warn" : "ok"}
          hint={`${t.open_issues - t.open_high_issues} findings for reading`}
          to={to("issues")}
        />
        <Kpi label="Seized items read" value={t.seized_items} icon="tally" to={to("seizures")} />
        <Kpi label="Items not supplied" value={t.items_not_supplied} icon="inbox" tone={t.items_not_supplied > 0 ? "warn" : undefined} hint="by the tally so far" to={to("register")} />
      </div>

      <div className="cols-main-side">
        <section className="card" aria-labelledby="ov-attention">
          <div className="card-head">
            <h2 id="ov-attention">Needs your attention</h2>
            {waiting === 0 ? <Badge tone="ok">nothing waiting</Badge> : <Badge tone="warn">{waiting} waiting</Badge>}
          </div>
          <ul className="attention">
            {attention.map((a) => {
              const body = (
                <>
                  <span className="attention-count">{a.n}</span>
                  <span className="attention-label">{a.label}</span>
                  {a.to && a.n > 0 && <Icon name="chevronRight" />}
                </>
              );
              return (
                <li key={a.label} className={a.n === 0 ? "attention-zero" : undefined}>
                  {a.to && a.n > 0 ? (
                    <Link className="attention-row" to={a.to}>
                      {body}
                    </Link>
                  ) : (
                    <div className="attention-row">{body}</div>
                  )}
                </li>
              );
            })}
          </ul>
          {!only && waiting > 0 && <p className="muted small">These counts cover all your cases. Open a file below, or a case, to work on them.</p>}
        </section>

        <div className="stack">
          <section className="card" aria-labelledby="ov-states">
            <div className="card-head">
              <h2 id="ov-states">Files by state</h2>
              <span className="muted small tnum">{t.files} in all</span>
            </div>
            {data.files_by_state.length === 0 ? (
              <p className="muted">No file has been uploaded yet.</p>
            ) : (
              <ul className="bars">
                {data.files_by_state.map((s) => (
                  <li key={s.state} className="bar-row">
                    <span>{fileStateLabel(s.state)}</span>
                    <span className="bar-track" aria-hidden="true">
                      <span className="bar-fill" style={{ width: `${t.files > 0 ? (s.n / t.files) * 100 : 0}%` }} />
                    </span>
                    <span className="num">{s.n}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <LanguageModelCard model={data.language_model} />
        </div>
      </div>

      <section className="section" aria-labelledby="ov-files">
        <div className="section-head">
          <h2 id="ov-files">Files waiting for review</h2>
        </div>
        <WaitingFiles files={data.files_waiting_for_review} />
      </section>

      <div className="cols-2 section">
        <section aria-labelledby="ov-jobs">
          <div className="section-head">
            <h2 id="ov-jobs">Recent jobs</h2>
            <Link to="/processing">Processing</Link>
            <span className="muted small">{data.jobs_by_status.length === 0 ? "no job has run" : data.jobs_by_status.map((j) => `${j.n} ${humanise(j.status)}`).join(" · ")}</span>
          </div>
          <RecentJobs jobs={data.recent_jobs} />
        </section>
        <section aria-labelledby="ov-cases">
          <div className="section-head">
            <h2 id="ov-cases">Recent cases</h2>
            <Link to="/cases">All cases</Link>
          </div>
          <RecentCases cases={data.recent_cases} />
        </section>
      </div>

      {data.issues_by_kind.length > 0 && (
        <section className="section" aria-labelledby="ov-issues">
          <div className="section-head">
            <h2 id="ov-issues">Open issues by kind</h2>
          </div>
          <DataTable
            rows={data.issues_by_kind}
            rowKey={(r) => `${r.kind}|${r.severity}`}
            caption="Open issues by kind and severity"
            noun="kinds"
            plain
            columns={[
              { id: "kind", header: "Kind of issue", value: (r) => humanise(r.kind), rowHeader: true },
              { id: "severity", header: "Severity", value: (r) => r.severity, cell: (r) => <Badge tone={r.severity === "high" ? "bad" : "warn"}>{r.severity}</Badge> },
              { id: "n", header: "Open", value: (r) => r.n, align: "right" },
            ]}
          />
        </section>
      )}
    </>
  );
}

function LanguageModelCard({ model }: { model: Overview["language_model"] }) {
  return (
    <section className="card" aria-labelledby="ov-model">
      <div className="card-head">
        <h2 id="ov-model">Language model</h2>
        {model.enabled ? <Badge tone="ai">switched on</Badge> : <Badge tone="neutral">switched off</Badge>}
      </div>
      {model.enabled ? (
        <p>
          Model <code>{model.model ?? "name not reported"}</code> · <span className="tnum">{model.calls_last_24h}</span> call{model.calls_last_24h === 1 ? "" : "s"} in the last 24 hours.
        </p>
      ) : (
        <p>Only the exact rules are reading the papers. Hard pages and unlabelled pages are left for a person.</p>
      )}
      <p className="muted small">The model only suggests. Its rows are marked “Language model” until a named person confirms them.</p>
    </section>
  );
}

function WaitingFiles({ files }: { files: OverviewFile[] }) {
  const navigate = useNavigate();
  const columns: Column<OverviewFile>[] = [
    { id: "file", header: "File", value: (f) => f.file_name, rowHeader: true, cell: (f) => <Link to={`/cases/${f.case_id}/books/${f.id}/spans`}>{f.file_name}</Link> },
    { id: "case", header: "Case", value: (f) => f.case_label, cell: (f) => <Link to={`/cases/${f.case_id}`}>{f.case_label}</Link> },
    { id: "kind", header: "Kind", value: (f) => (f.kind === "chargesheet" ? "Charge sheet" : "Supplementary") },
    { id: "state", header: "State", value: (f) => fileStateLabel(f.state), cell: (f) => <Badge tone={f.state === "failed" ? "bad" : "warn"}>{fileStateLabel(f.state)}</Badge> },
    { id: "pages", header: "Pages", value: (f) => f.page_count, align: "right" },
    {
      id: "spans",
      header: "Labels that need a person",
      value: (f) => f.spans_unconfirmed,
      align: "right",
      cell: (f) => (f.spans_unconfirmed > 0 ? <Link to={`/cases/${f.case_id}/books/${f.id}/spans?show=unconfirmed`}>{f.spans_unconfirmed}</Link> : 0),
    },
    {
      id: "issues",
      header: "Open issues",
      value: (f) => f.open_issues,
      align: "right",
      cell: (f) => (f.open_issues > 0 ? <Link to={`/cases/${f.case_id}/issues?book=${f.id}`}>{f.open_issues}</Link> : 0),
    },
    { id: "uploaded", header: "Uploaded", value: (f) => f.uploaded_at, kind: "nowrap", cell: (f) => formatDateTime(f.uploaded_at) },
  ];
  return (
    <DataTable
      rows={files}
      columns={columns}
      rowKey={(f) => f.id}
      caption="Files waiting for review"
      noun="files"
      filter={files.length > 6}
      pageSize={0}
      onRowClick={(f) => navigate(`/cases/${f.case_id}/books/${f.id}/spans`)}
      empty="No file is waiting for review, and none has failed."
    />
  );
}

function RecentJobs({ jobs }: { jobs: OverviewJob[] }) {
  const progress = useProcessing().data?.jobs ?? [];
  const columns: Column<OverviewJob>[] = [
    { id: "id", header: "Job", value: (j) => j.id, kind: "mono", cell: (j) => <Link to={`/cases/${j.case_id}?tab=jobs#job-${j.id}`}>{j.id}</Link> },
    { id: "status", header: "Status", value: (j) => humanise(j.status), cell: (j) => <Badge tone={jobTone(j.status)}>{humanise(j.status)}</Badge> },
    { id: "what", header: "What", value: (j) => `${humanise(j.kind)} ${j.file_name ?? ""}`, cell: (j) => (
        <>
          {humanise(j.kind)}
          <span className="cell-sub">{j.file_name ?? j.case_label}</span>
        </>
      ) },
    {
      id: "stage",
      header: "Stage and progress",
      kind: "medium",
      value: (j) => (j.stage ? humanise(j.stage) : null),
      cell: (j) => {
        const p = progress.find((x) => x.id === j.id);
        if (p && (p.status === "running" || p.status === "queued")) return <JobProgress job={p} />;
        return j.stage ? humanise(j.stage) : <Dash />;
      },
    },
    { id: "started", header: "Started", value: (j) => j.created_at, kind: "nowrap", cell: (j) => formatDateTime(j.created_at) },
  ];
  return <DataTable rows={jobs} columns={columns} rowKey={(j) => j.id} caption="The last jobs" noun="jobs" plain rowClass={(j) => (j.status === "failed" ? "row-flag" : undefined)} empty="No job has run yet." />;
}

function RecentCases({ cases }: { cases: OverviewCase[] }) {
  const navigate = useNavigate();
  const columns: Column<OverviewCase>[] = [
    { id: "label", header: "Case", value: (c) => c.label, rowHeader: true, cell: (c) => <Link to={`/cases/${c.id}`}>{c.label}</Link> },
    { id: "court", header: "Court", value: (c) => c.court },
    { id: "files", header: "Files", value: (c) => c.files, align: "right" },
    { id: "activity", header: "Last activity", value: (c) => c.last_activity ?? c.created_at, kind: "nowrap", cell: (c) => formatDateTime(c.last_activity ?? c.created_at) },
  ];
  return <DataTable rows={cases} columns={columns} rowKey={(c) => c.id} caption="Cases with the latest activity" noun="cases" plain onRowClick={(c) => navigate(`/cases/${c.id}`)} empty="No case yet." />;
}
