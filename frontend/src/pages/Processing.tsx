/**
 * Processing: what is being read right now, how far it has got, and whether the worker is alive.
 * Built from GET /processing only. The page asks again every 3 seconds while a job is running or queued.
 */
import { useState } from "react";
import { Link } from "react-router-dom";
import type { JobSummary, ProcessingJob } from "../api/types";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Dash, EmptyState, Kpi, PageHeader } from "../components/kit";
import { formatDuration, formatPercent, isLive, JobProgress, phaseWords, ProgressBar, signOfLife, stageCount, Stepper, useProcessing } from "../components/Progress";
import { jobTone } from "../components/StatusBadge";
import { Badge, ErrorNote, Skeleton } from "../components/ui";
import { formatDateTime, humanise } from "../lib/format";
import { JobDrawer } from "./case/Jobs";

function clock(ms: number): string {
  const d = new Date(ms);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`;
}

function secondsBetween(from: string | null, to: string | null): number | null {
  if (!from || !to) return null;
  const a = Date.parse(from);
  const b = Date.parse(to);
  return Number.isFinite(a) && Number.isFinite(b) && b >= a ? (b - a) / 1000 : null;
}

/** The job as the case's job drawer expects it. Nothing is added: the same fields under their older names. */
function asSummary(j: ProcessingJob): JobSummary {
  return { id: j.id, kind: j.kind, book_id: j.book_id, file_name: j.file_name, status: j.status, stage: j.stage, attempts: j.attempts, last_error: j.last_error, created_by: j.created_by, created_at: j.created_at, finished_at: j.finished_at, payload: null };
}

export function ProcessingPage() {
  const processing = useProcessing();
  const [openId, setOpenId] = useState<number | null>(null);
  const jobs = processing.data?.jobs ?? [];
  const live = jobs.filter(isLive);
  const others = jobs.filter((j) => !isLive(j));
  const open = jobs.find((j) => j.id === openId) ?? null;

  return (
    <div>
      <PageHeader
        title="Processing"
        sub="What is being read right now, how far it has got, and what is waiting for you. This screen refreshes by itself; you can leave it and come back."
        actions={
          processing.data && (
            <span className="muted small" role="status">
              <span className="tnum">updated {clock(processing.dataUpdatedAt)}</span> · refreshes every {live.length > 0 ? "3" : "15"} seconds
            </span>
          )
        }
      />
      {processing.isPending ? (
        <div role="status" aria-live="polite">
          <span className="sr-only">Loading the jobs…</span>
          <Skeleton lines={5} tiles />
          <Skeleton lines={4} />
        </div>
      ) : processing.isError ? (
        <div>
          <ErrorNote error={processing.error} title="Could not load the jobs." />
          <button type="button" className="btn" onClick={() => void processing.refetch()}>
            Try again
          </button>
        </div>
      ) : jobs.length === 0 ? (
        <EmptyState
          icon="activity"
          title="Nothing has been queued yet"
          actions={
            <Link className="btn btn-primary" to="/cases">
              Go to the cases
            </Link>
          }
        >
          <p>When a charge sheet is uploaded, its reading appears here with the stage it is in and the percentage done.</p>
        </EmptyState>
      ) : (
        <>
          <div className="kpis">
            <Kpi label="Running" value={processing.data.summary.running} icon="activity" />
            <Kpi label="Queued" value={processing.data.summary.queued} icon="clock" />
            <Kpi label="Waiting for your review" value={processing.data.summary.waiting_review} tone={processing.data.summary.waiting_review > 0 ? "warn" : undefined} />
            <Kpi label="Failed" value={processing.data.summary.failed} tone={processing.data.summary.failed > 0 ? "bad" : undefined} />
            <Kpi label="Finished in the last 24 hours" value={processing.data.summary.done_last_24h} />
          </div>

          <section className="section" aria-labelledby="proc-now">
            <div className="section-head">
              <h2 id="proc-now">Working now</h2>
            </div>
            {live.length === 0 ? (
              <p className="state state-empty">Nothing is running and nothing is queued. The worker is idle.</p>
            ) : (
              live.map((j) => <LiveJobCard key={j.id} job={j} />)
            )}
          </section>

          <section className="section" aria-labelledby="proc-recent">
            <div className="section-head">
              <h2 id="proc-recent">Recent</h2>
            </div>
            <RecentJobs jobs={others} selected={openId} onOpen={setOpenId} />
          </section>
        </>
      )}
      {open && <JobDrawer job={asSummary(open)} onClose={() => setOpenId(null)} />}
    </div>
  );
}

function LiveJobCard({ job }: { job: ProcessingJob }) {
  const title = job.file_name ?? phaseWords(job);
  const running = job.status === "running";
  const elapsed = formatDuration(job.stage_elapsed_seconds);
  const eta = formatDuration(job.eta_seconds);
  const life = signOfLife(job);

  return (
    <article className={`card job-card${job.stalled ? " job-card-stalled" : ""}`} aria-label={`Job ${job.id}: ${title}`}>
      <div className="card-head">
        <div>
          <h3>
            {job.book_id !== null && job.file_name ? <Link to={`/cases/${job.case_id}/books/${job.book_id}/pages/1`}>{job.file_name}</Link> : title}{" "}
            <Badge tone={jobTone(job.status)}>{humanise(job.status)}</Badge>
          </h3>
          <p className="muted small">
            <Link to={`/cases/${job.case_id}`}>{job.case_label}</Link> · {phaseWords(job)}
            {job.page_count !== null ? ` · ${job.page_count.toLocaleString("en-IN")} pages in the file` : ""} · job {job.id}
            {job.attempts > 1 ? ` · attempt ${job.attempts} of ${job.max_attempts}` : ""}
          </p>
        </div>
        <Link className="btn btn-small" to={`/cases/${job.case_id}?tab=jobs#job-${job.id}`}>
          Open in the case
        </Link>
      </div>

      {job.stalled && (
        <div className="error-note" role="alert">
          <strong className="error-title">This job looks stopped.</strong>
          <p>
            It is marked as running, but the worker has given no sign of life for over 2 minutes{formatDuration(job.heartbeat_age_seconds) ? ` (the last one was ${formatDuration(job.heartbeat_age_seconds)} ago)` : ""}. Tell your
            administrator; the percentage below is where it was when it was last heard from.
          </p>
        </div>
      )}

      {running ? (
        <>
          <div className="job-overall">
            <span className="job-percent tnum">{formatPercent(job.percent)}</span>
            <div className="job-overall-bar">
              <ProgressBar percent={job.percent} label={`Overall progress of ${title}`} tone={job.stalled ? "bad" : undefined} large />
              <span className="muted small">of the whole job</span>
            </div>
          </div>
          <dl className="facts">
            <div className="facts-wide">
              <dt>Stage now</dt>
              <dd>
                <strong>{job.stage_label ?? (job.stage ? humanise(job.stage) : "not reported")}</strong>: <span className="tnum">{stageCount(job)}</span>
                <ProgressBar percent={job.stage_done !== null && job.stage_total !== null ? job.stage_percent : null} label={`Progress of the stage ${job.stage_label ?? job.stage ?? ""}`} />
              </dd>
            </div>
            <div>
              <dt>Time in this stage</dt>
              <dd className="tnum">{elapsed ?? <Dash />}</dd>
            </div>
            <div>
              <dt>Time left for this stage</dt>
              <dd className="tnum">{eta !== null ? `about ${eta} (estimate)` : <span className="muted">no estimate yet</span>}</dd>
            </div>
            <div>
              <dt>Last sign of life</dt>
              <dd className="tnum">{life ?? <span className="muted">none recorded</span>}</dd>
            </div>
            <div>
              <dt>Started</dt>
              <dd className="tnum">{job.started_at ? formatDateTime(job.started_at) : <Dash />}</dd>
            </div>
          </dl>
        </>
      ) : (
        <p>
          <Icon name="clock" /> <strong>{job.queue_position !== null ? (job.queue_position === 1 ? "Next in the queue." : `Place ${job.queue_position} in the queue.`) : "Waiting in the queue."}</strong>{" "}
          <span className="muted">Queued {formatDateTime(job.created_at)} by {job.created_by ?? "the system"}. It starts when the job in front of it ends.</span>
        </p>
      )}

      <h4>Stages</h4>
      <Stepper stages={job.stages} label={`Stages of job ${job.id}`} />
    </article>
  );
}

function RecentJobs({ jobs, selected, onOpen }: { jobs: ProcessingJob[]; selected: number | null; onOpen: (id: number) => void }) {
  const columns: Column<ProcessingJob>[] = [
    {
      id: "file",
      header: "File",
      value: (j) => j.file_name,
      rowHeader: true,
      fixed: true,
      kind: "medium",
      cell: (j) => (j.book_id !== null && j.file_name ? <Link to={`/cases/${j.case_id}/books/${j.book_id}/pages/1`}>{j.file_name}</Link> : <span className="muted">whole case</span>),
    },
    { id: "case", header: "Case", kind: "medium", value: (j) => j.case_label, cell: (j) => <Link to={`/cases/${j.case_id}`}>{j.case_label}</Link> },
    { id: "what", header: "What", kind: "nowrap", value: (j) => phaseWords(j) },
    {
      id: "status",
      header: "Status",
      value: (j) => humanise(j.status),
      cell: (j) => (
        <>
          <Badge tone={jobTone(j.status)}>{humanise(j.status)}</Badge>
          {j.status === "waiting_review" && j.book_id !== null && (
            <span className="cell-sub">
              <Link to={`/cases/${j.case_id}/books/${j.book_id}/spans`}>Review now</Link>
            </span>
          )}
        </>
      ),
    },
    { id: "percent", header: "Done", value: (j) => j.percent, kind: "medium", cell: (j) => <JobProgress job={j} /> },
    { id: "started", header: "Started", value: (j) => j.started_at ?? j.created_at, kind: "nowrap", cell: (j) => formatDateTime(j.started_at ?? j.created_at) },
    { id: "finished", header: "Finished", value: (j) => j.finished_at, kind: "nowrap", cell: (j) => (j.finished_at ? formatDateTime(j.finished_at) : <Dash />) },
    { id: "duration", header: "Took", value: (j) => secondsBetween(j.started_at, j.finished_at), align: "right", cell: (j) => formatDuration(secondsBetween(j.started_at, j.finished_at)) ?? <Dash /> },
    { id: "error", header: "Error", value: (j) => j.last_error, kind: "wide", cell: (j) => (j.last_error ? <span className="error-inline">{j.last_error}</span> : <Dash />) },
    { id: "id", header: "Job", value: (j) => j.id, kind: "mono", align: "right", hiddenByDefault: true },
    { id: "by", header: "Started by", value: (j) => j.created_by, hiddenByDefault: true },
  ];
  return (
    <DataTable
      rows={jobs}
      columns={columns}
      rowKey={(j) => j.id}
      caption="Jobs that are not running or queued"
      noun="jobs"
      prefsKey="processing"
      selectedKey={selected}
      onRowClick={(j) => onOpen(j.id)}
      rowClass={(j) => (j.status === "failed" ? "row-flag" : undefined)}
      empty="No other job yet."
    />
  );
}
