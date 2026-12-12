import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import * as ep from "../../api/endpoints";
import type { JobEvent, JobSummary } from "../../api/types";
import { DataTable, type Column } from "../../components/DataTable";
import { Dash, Val } from "../../components/kit";
import { JobProgress, Stepper, useProcessing } from "../../components/Progress";
import { jobTone } from "../../components/StatusBadge";
import { Badge, Drawer, ErrorNote, QueryView } from "../../components/ui";
import { formatDateTime, humanise } from "../../lib/format";

const LIVE = new Set(["queued", "running"]);

/** The jobs of a case as a table. A row opens the stages of that job; "#job-12" in the address opens job 12. */
export function JobsSection({ caseId }: { caseId: number }) {
  const hash = useLocation().hash;
  const linked = /^#job-(\d+)$/.exec(hash);
  const [openId, setOpenId] = useState<number | null>(linked ? Number(linked[1]) : null);
  useEffect(() => {
    if (linked) setOpenId(Number(linked[1]));
    // only when the address changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hash]);
  const jobs = useQuery({
    queryKey: ["jobs", caseId],
    queryFn: () => ep.caseJobs(caseId),
    refetchInterval: (q) => (q.state.data?.some((j) => LIVE.has(j.status)) ? 2000 : false),
  });
  const live = jobs.data?.some((j) => LIVE.has(j.status)) ?? false;
  const open = jobs.data?.find((j) => j.id === openId) ?? null;
  const progress = useProcessing().data?.jobs ?? [];
  const progressOf = (id: number) => progress.find((p) => p.id === id);

  const columns: Column<JobSummary>[] = [
    { id: "id", header: "Job", value: (j) => j.id, kind: "mono", rowHeader: true, fixed: true },
    { id: "status", header: "Status", value: (j) => humanise(j.status), cell: (j) => <Badge tone={jobTone(j.status)}>{humanise(j.status)}</Badge> },
    { id: "progress", header: "Done", kind: "medium", value: (j) => progressOf(j.id)?.percent ?? null, cell: (j) => {
        const p = progressOf(j.id);
        return p ? <JobProgress job={p} /> : <Dash />;
      } },
    { id: "kind", header: "Kind of job", value: (j) => humanise(j.kind) },
    { id: "file", header: "File", value: (j) => j.file_name ?? null },
    { id: "stage", header: "Stage reached", value: (j) => (j.stage ? humanise(j.stage) : null) },
    { id: "attempts", header: "Attempts", value: (j) => j.attempts, align: "right" },
    { id: "created", header: "Started", value: (j) => j.created_at, kind: "nowrap", cell: (j) => formatDateTime(j.created_at) },
    { id: "by", header: "Started by", value: (j) => j.created_by ?? null },
    { id: "finished", header: "Finished", value: (j) => j.finished_at, kind: "nowrap", cell: (j) => (j.finished_at ? formatDateTime(j.finished_at) : <span className="muted">not yet</span>) },
    { id: "error", header: "Last error", value: (j) => j.last_error, kind: "wide", cell: (j) => (j.last_error ? <span className="error-inline">{j.last_error}</span> : <Dash />) },
  ];

  return (
    <section aria-label="Jobs" id="jobs">
      <p className="muted">Each upload and each “Continue processing” runs as a job. Click a job to see its stages.</p>
      {live && (
        <p className="notice" role="status">
          A job is queued or running; this list refreshes every two seconds.
        </p>
      )}
      <QueryView query={jobs} what="the jobs">
        {(list) => (
          <DataTable
            rows={list}
            columns={columns}
            rowKey={(j) => j.id}
            caption="Jobs of this case"
            noun="jobs"
            prefsKey="jobs"
            selectedKey={openId}
            onRowClick={(j) => setOpenId(j.id)}
            rowClass={(j) => (j.status === "failed" ? "row-flag" : undefined)}
            empty="No job has run for this case."
          />
        )}
      </QueryView>
      {open && <JobDrawer job={open} onClose={() => setOpenId(null)} />}
    </section>
  );
}

export function JobDrawer({ job, onClose }: { job: JobSummary; onClose: () => void }) {
  const progress = useProcessing().data?.jobs.find((p) => p.id === job.id);
  const detail = useQuery({
    queryKey: ["job", job.id, job.status, job.stage],
    queryFn: () => ep.getJob(job.id),
    refetchInterval: LIVE.has(job.status) ? 2000 : false,
  });
  const columns: Column<JobEvent & { n: number }>[] = [
    { id: "at", header: "Time", value: (e) => e.at, kind: "nowrap", cell: (e) => formatDateTime(e.at) },
    { id: "stage", header: "Stage", value: (e) => (e.stage ? humanise(e.stage) : null) },
    {
      id: "level",
      header: "Level",
      value: (e) => e.level,
      cell: (e) => <Badge tone={e.level === "ok" ? "ok" : e.level === "error" || e.level === "failed" ? "bad" : e.level === "warning" ? "warn" : "neutral"}>{e.level}</Badge>,
    },
    { id: "message", header: "Message", value: (e) => e.message, kind: "wide" },
    { id: "seconds", header: "Seconds", align: "right", value: (e) => (typeof e.stats?.seconds === "number" ? e.stats.seconds : null) },
    {
      id: "numbers",
      header: "Numbers reported",
      kind: "wide",
      value: (e) =>
        Object.entries(e.stats ?? {})
          .filter(([k]) => k !== "seconds")
          .map(([k, v]) => `${humanise(k)}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
          .join(" · ") || null,
    },
  ];
  return (
    <Drawer title={`Job ${job.id}: ${humanise(job.kind)}`} onClose={onClose}>
      <dl className="facts">
        <div>
          <dt>Status</dt>
          <dd>
            <Badge tone={jobTone(job.status)}>{humanise(job.status)}</Badge>
          </dd>
        </div>
        <div>
          <dt>File</dt>
          <dd>
            <Val>{job.file_name ?? null}</Val>
          </dd>
        </div>
        <div>
          <dt>Stage reached</dt>
          <dd>
            <Val>{job.stage ? humanise(job.stage) : null}</Val>
          </dd>
        </div>
        <div>
          <dt>Attempts</dt>
          <dd className="tnum">{job.attempts}</dd>
        </div>
        <div>
          <dt>Started</dt>
          <dd>
            {formatDateTime(job.created_at)} by <Val>{job.created_by ?? null}</Val>
          </dd>
        </div>
        <div>
          <dt>Finished</dt>
          <dd>{job.finished_at ? formatDateTime(job.finished_at) : "not yet"}</dd>
        </div>
      </dl>
      {job.last_error && <ErrorNote error={new Error(job.last_error)} title="Last error reported by the job" />}
      {progress && (
        <>
          <h3>Progress</h3>
          <JobProgress job={progress} />
          <Stepper stages={progress.stages} label={`Stages of job ${job.id}`} />
        </>
      )}
      <h3>What each stage reported</h3>
      <QueryView query={detail} what="the stages of the job">
        {(d) => (
          <DataTable
            rows={d.events.map((e, n) => ({ ...e, n }))}
            columns={columns}
            rowKey={(e) => e.n}
            caption={`Stages of job ${job.id}`}
            noun="stages"
            plain
            sortable={false}
            empty="This job has recorded no stage yet."
          />
        )}
      </QueryView>
    </Drawer>
  );
}
