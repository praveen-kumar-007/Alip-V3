/**
 * How far a job has got: one progress bar and one list of stages, used on the Processing screen, the case's
 * Jobs tab, the file panel and the Overview. Every number shown is the one GET /processing returned; when the
 * server gives no count for a stage the screen says so instead of showing 0%.
 */
import { useQuery } from "@tanstack/react-query";
import * as ep from "../api/endpoints";
import type { ProcessingJob, ProcessingStage } from "../api/types";
import { Icon } from "./icons";

const LIVE = new Set(["queued", "running"]);

export function isLive(job: Pick<ProcessingJob, "status">): boolean {
  return LIVE.has(job.status);
}

/**
 * The one request behind every progress display. It is asked again every 3 seconds while something is running
 * or queued and every 15 seconds otherwise; the browser stops asking while the tab is hidden.
 */
export function useProcessing() {
  return useQuery({
    queryKey: ["processing"],
    queryFn: ep.processing,
    refetchInterval: (q) => (q.state.data?.jobs.some(isLive) ? 3000 : 15_000),
    refetchIntervalInBackground: false,
    staleTime: 2000,
  });
}

/** "45 s", "3 min 20 s", "1 h 12 min". Null stays null: the caller decides what to say. */
export function formatDuration(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return null;
  const s = Math.round(seconds);
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

/** One decimal, as the server sends it: 47.5 → "47.5%", 100 → "100%". */
export function formatPercent(value: number): string {
  const clamped = Math.min(100, Math.max(0, value));
  return `${Number.isInteger(clamped) ? clamped : clamped.toFixed(1)}%`;
}

/** What kind of work the job is, in plain words. */
export function phaseWords(job: Pick<ProcessingJob, "kind" | "phase">): string {
  if (job.kind === "retally") return "Running the tally again";
  if (job.kind === "reindex") return "Rebuilding the search index";
  if (job.kind === "seizure_check") return "Checking not-found articles by the rules R1–R9";
  if (job.phase === 1) return "Reading the file";
  if (job.phase === 2) return "Extracting the details";
  return "Processing";
}

/** "212 of 446 pages (47.5%)", or the plain statement that this stage has no count. */
export function stageCount(job: ProcessingJob): string {
  if (job.stage_done === null || job.stage_total === null) return "no count for this stage";
  const unit = job.stage_unit ?? "steps";
  const share = job.stage_percent !== null ? ` (${formatPercent(job.stage_percent)})` : "";
  return `${job.stage_done.toLocaleString("en-IN")} of ${job.stage_total.toLocaleString("en-IN")} ${unit}${share}`;
}

/** "worker active 4 s ago": the last time the worker said it was alive. */
export function signOfLife(job: ProcessingJob): string | null {
  const age = formatDuration(job.heartbeat_age_seconds);
  if (age === null) return null;
  return job.stalled ? `last heard from ${age} ago` : `worker active ${age} ago`;
}

export function ProgressBar({ percent, label, tone, large }: { percent: number | null; label: string; tone?: "bad" | "waiting"; large?: boolean }) {
  const known = percent !== null;
  const value = known ? Math.min(100, Math.max(0, percent)) : null;
  return (
    <div
      className={`progress${large ? " progress-large" : ""}${tone ? ` progress-${tone}` : ""}${known ? "" : " progress-unknown"}`}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={value ?? undefined}
      aria-valuetext={value !== null ? formatPercent(value) : "no count"}
    >
      <span className="progress-fill" style={value !== null ? { width: `${value}%` } : undefined} />
    </div>
  );
}

/** The short form for a table cell or a panel: the percentage, the bar, and one line saying what is happening. */
export function JobProgress({ job }: { job: ProcessingJob }) {
  const name = job.file_name ?? phaseWords(job);
  if (job.status === "queued") {
    return (
      <div className="job-progress">
        <ProgressBar percent={0} label={`Progress of ${name}`} tone="waiting" />
        <span className="cell-sub">{job.queue_position !== null ? `Waiting in the queue, place ${job.queue_position}` : "Waiting in the queue"}</span>
      </div>
    );
  }
  return (
    <div className="job-progress">
      <span className="job-progress-head">
        <strong className="tnum">{formatPercent(job.percent)}</strong>
        <ProgressBar percent={job.percent} label={`Progress of ${name}`} tone={job.stalled || job.status === "failed" ? "bad" : undefined} />
      </span>
      {job.status === "running" && (
        <span className="cell-sub">
          {job.stage_label ?? job.stage ?? "Working"}: {stageCount(job)}
        </span>
      )}
      {job.stalled && <span className="error-inline small">No sign of life from the worker for over 2 minutes.</span>}
    </div>
  );
}

const STAGE_WORDS: Record<ProcessingStage["status"], string> = {
  done: "done",
  warn: "done, with a warning",
  running: "running now",
  waiting: "not started yet",
  failed: "failed",
  blocked: "did not start",
};

function StageMark({ status }: { status: ProcessingStage["status"] }) {
  if (status === "running") return <span className="spinner" aria-hidden="true" />;
  if (status === "done") return <Icon name="check" />;
  if (status === "warn" || status === "blocked") return <Icon name="alert" />;
  if (status === "failed") return <Icon name="close" />;
  return <span className="step-dot" aria-hidden="true" />;
}

/** Every stage of the job in order, each with its state in words and the time it took. */
export function Stepper({ stages, label }: { stages: ProcessingStage[]; label: string }) {
  if (stages.length === 0) return <p className="muted small">The server listed no stages for this job.</p>;
  return (
    <ol className="stepper" aria-label={label}>
      {stages.map((s) => (
        <li key={s.name} className={`step step-${s.status}`} aria-current={s.status === "running" ? "step" : undefined}>
          <span className="step-mark">
            <StageMark status={s.status} />
          </span>
          <span className="step-body">
            <span className="step-label">{s.label}</span>
            <span className="step-meta">
              {STAGE_WORDS[s.status]}
              {formatDuration(s.seconds) !== null && s.status !== "waiting" ? ` · ${formatDuration(s.seconds)}` : ""}
            </span>
            {s.message && <span className="step-message">{s.message}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}
