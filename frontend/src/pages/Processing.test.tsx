/** The Processing screen and the progress shown elsewhere, from stubbed answers of GET /processing. All data is SYNTHETIC. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import type { Processing, ProcessingJob, ProcessingStage } from "../api/types";
import { formatDuration, formatPercent, ProgressBar, stageCount } from "../components/Progress";
import { clearPrefs } from "../lib/prefs";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";

const stage = (name: string, label: string, status: ProcessingStage["status"], seconds: number | null = null, message: string | null = null): ProcessingStage => ({ name, label, status, seconds, message, weight: 1 });

function job(over: Partial<ProcessingJob>): ProcessingJob {
  return {
    id: 1, kind: "pipeline", status: "running", case_id: 1, case_label: "SYNTHETIC CASE", book_id: 7, file_name: "synthetic-446.pdf", book_kind: "chargesheet", page_count: 446, phase: 1,
    created_by: "reviewer", created_at: "2026-12-01T10:00:00+05:30", started_at: "2026-12-01T10:00:05+05:30", finished_at: null, heartbeat_at: "2026-12-01T10:12:00+05:30", heartbeat_age_seconds: 4,
    stalled: false, attempts: 1, max_attempts: 3, last_error: null, queue_position: null, percent: 38.2, stage: "ocr", stage_label: "Reading every page twice", stage_done: 212, stage_total: 446,
    stage_unit: "pages", stage_percent: 47.5, stage_started_at: "2026-12-01T10:01:00+05:30", stage_elapsed_seconds: 660, eta_seconds: 730,
    stages: [stage("ingest", "Storing the file", "done", 3.2), stage("ocr", "Reading every page twice", "running", 660), stage("pages", "Page numbers", "waiting"), stage("spans", "Labelling the pages", "waiting")],
    ...over,
  };
}

const answer = (jobs: ProcessingJob[], summary: Partial<Processing["summary"]> = {}): Processing => ({
  now: "2026-12-01T10:12:04+05:30",
  summary: { running: jobs.filter((j) => j.status === "running").length, queued: jobs.filter((j) => j.status === "queued").length, waiting_review: 0, failed: 0, done_last_24h: 0, ...summary },
  jobs,
});

describe("progress in words", () => {
  it("formats durations, percentages and the count of a stage; a missing count is said, not shown as 0%", () => {
    expect(formatDuration(4)).toBe("4 s");
    expect(formatDuration(200)).toBe("3 min 20 s");
    expect(formatDuration(4330)).toBe("1 h 12 min");
    expect(formatDuration(null)).toBeNull();
    expect(formatPercent(47.5)).toBe("47.5%");
    expect(formatPercent(100)).toBe("100%");
    expect(stageCount(job({}))).toBe("212 of 446 pages (47.5%)");
    expect(stageCount(job({ stage_done: null, stage_total: null, stage_percent: null }))).toBe("no count for this stage");
  });

  it("the bar is a progressbar with its value; without a count it carries no value", () => {
    const { rerender } = render(<ProgressBar percent={47.5} label="Progress of x" />);
    const bar = screen.getByRole("progressbar", { name: "Progress of x" });
    expect(bar).toHaveAttribute("aria-valuenow", "47.5");
    expect(bar).toHaveAttribute("aria-valuemin", "0");
    expect(bar).toHaveAttribute("aria-valuemax", "100");
    rerender(<ProgressBar percent={null} label="Progress of x" />);
    expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "no count");
  });
});

describe("Processing", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("a running job: file, case, phase in words, overall percentage, the stage with its exact count, times, sign of life, and every stage", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /processing": answer([job({})], { waiting_review: 2, done_last_24h: 5 }) });
    renderApp("/processing");
    const card = await screen.findByRole("article", { name: "Job 1: synthetic-446.pdf" });
    expect(within(card).getByRole("link", { name: "synthetic-446.pdf" })).toHaveAttribute("href", "/cases/1/books/7/pages/1");
    expect(within(card).getByRole("link", { name: "SYNTHETIC CASE" })).toHaveAttribute("href", "/cases/1");
    expect(card).toHaveTextContent("Reading the file");
    expect(card).toHaveTextContent("446 pages in the file");
    expect(within(card).getByText("38.2%")).toHaveClass("job-percent");
    expect(within(card).getByRole("progressbar", { name: "Overall progress of synthetic-446.pdf" })).toHaveAttribute("aria-valuenow", "38.2");
    expect(card).toHaveTextContent("Reading every page twice: 212 of 446 pages (47.5%)");
    expect(within(card).getByRole("progressbar", { name: "Progress of the stage Reading every page twice" })).toHaveAttribute("aria-valuenow", "47.5");
    expect(card).toHaveTextContent("11 min 0 s");
    expect(card).toHaveTextContent("about 12 min 10 s (estimate)");
    expect(card).toHaveTextContent("worker active 4 s ago");
    expect(within(card).queryByRole("alert")).toBeNull();
    const steps = within(within(card).getByRole("list", { name: "Stages of job 1" })).getAllByRole("listitem");
    expect(steps.map((s) => s.textContent)).toEqual(["Storing the filedone · 3 s", "Reading every page twicerunning now · 11 min 0 s", "Page numbersnot started yet", "Labelling the pagesnot started yet"]);
    expect(steps[1]).toHaveAttribute("aria-current", "step");

    expect(screen.getByText("Running").closest(".kpi")).toHaveTextContent("1");
    expect(screen.getByText("Waiting for your review").closest(".kpi")).toHaveTextContent("2");
    expect(screen.getByText("Finished in the last 24 hours").closest(".kpi")).toHaveTextContent("5");
    expect(screen.getByText(/^updated \d\d:\d\d:\d\d$/)).toBeInTheDocument();
    expect(screen.getByText(/refreshes every 3 seconds/)).toBeInTheDocument();
    // the side bar counts what is running or queued
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: /^Processing ?1 running or queued$/ })).toHaveAttribute("aria-current", "page");
  });

  it("a stage without a count says so and shows no percentage for the stage", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /processing": answer([job({ stage_done: null, stage_total: null, stage_percent: null, stage_unit: null, eta_seconds: null })]) });
    renderApp("/processing");
    const card = await screen.findByRole("article", { name: "Job 1: synthetic-446.pdf" });
    expect(card).toHaveTextContent("Reading every page twice: no count for this stage");
    expect(card).not.toHaveTextContent("0%");
    expect(within(card).getByRole("progressbar", { name: "Progress of the stage Reading every page twice" })).not.toHaveAttribute("aria-valuenow");
    expect(card).toHaveTextContent("no estimate yet");
    expect(within(card).getByText("38.2%")).toBeInTheDocument(); // the whole job still has its percentage
  });

  it("a stalled job carries a red warning with how long the worker has been silent", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /processing": answer([job({ stalled: true, heartbeat_age_seconds: 431 })]) });
    renderApp("/processing");
    const card = await screen.findByRole("article", { name: "Job 1: synthetic-446.pdf" });
    const alert = within(card).getByRole("alert");
    expect(alert).toHaveTextContent("This job looks stopped.");
    expect(alert).toHaveTextContent("the last one was 7 min 11 s ago");
    expect(card).toHaveClass("job-card-stalled");
    expect(within(card).getByRole("progressbar", { name: /^Overall progress/ })).toHaveClass("progress-bad");
  });

  it("a queued job shows its place in the queue; the others are a table with Review now, the error, and the job drawer", async () => {
    const queued = job({ id: 2, status: "queued", file_name: "synthetic-second.pdf", book_id: 8, queue_position: 2, percent: 0, started_at: null, heartbeat_at: null, heartbeat_age_seconds: null, stage: null, stage_label: null, stage_done: null, stage_total: null, stage_percent: null, stages: [stage("ingest", "Storing the file", "waiting")] });
    const review = job({ id: 3, status: "waiting_review", file_name: "synthetic-review.pdf", book_id: 9, percent: 55, finished_at: "2026-12-01T09:30:00+05:30", started_at: "2026-12-01T09:00:00+05:30" });
    const failed = job({ id: 4, status: "failed", file_name: "synthetic-failed.pdf", book_id: 10, percent: 12.5, last_error: "stage ocr: the PDF could not be opened", finished_at: "2026-12-01T08:00:40+05:30", started_at: "2026-12-01T08:00:00+05:30" });
    stubApi({
      "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" },
      "GET /processing": answer([queued, review, failed], { waiting_review: 1, failed: 1 }),
      "GET /jobs/4": { ...failed, case_id: 1, max_attempts: 3, payload: null, events: [] },
    });
    const u = userEvent.setup();
    renderApp("/processing");
    const card = await screen.findByRole("article", { name: "Job 2: synthetic-second.pdf" });
    expect(card).toHaveTextContent("Place 2 in the queue.");
    expect(within(card).queryByText(/of the whole job/)).toBeNull();
    expect(screen.getByText(/refreshes every 3 seconds/)).toBeInTheDocument();

    const table = screen.getByRole("table", { name: "Jobs that are not running or queued" });
    const reviewRow = within(table).getByRole("link", { name: "synthetic-review.pdf" }).closest("tr") as HTMLElement;
    expect(within(reviewRow).getByRole("link", { name: "Review now" })).toHaveAttribute("href", "/cases/1/books/9/spans");
    expect(within(reviewRow).getByText("55%")).toBeInTheDocument();
    expect(reviewRow).toHaveTextContent("30 min 0 s");
    const failedRow = within(table).getByRole("link", { name: "synthetic-failed.pdf" }).closest("tr") as HTMLElement;
    expect(within(failedRow).getByText("failed")).toHaveClass("badge-bad");
    expect(within(failedRow).getByText("stage ocr: the PDF could not be opened")).toHaveClass("error-inline");
    expect(within(failedRow).getByRole("progressbar")).toHaveClass("progress-bad");
    await u.click(within(failedRow).getByText("12.5%"));
    const drawer = await screen.findByRole("dialog", { name: "Job 4: pipeline" });
    expect(within(drawer).getByRole("list", { name: "Stages of job 4" })).toBeInTheDocument();
  });

  it("nothing queued ever: an empty state, and a slower refresh when nothing is working", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /processing": answer([]) });
    const first = renderApp("/processing");
    expect(await screen.findByRole("heading", { name: "Nothing has been queued yet" })).toBeInTheDocument();
    expect(first.container.querySelector(".kpi")).toBeNull();
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Processing" })).toBeInTheDocument(); // no count badge
    first.unmount();

    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /processing": answer([job({ id: 9, status: "done", percent: 100, finished_at: "2026-12-01T10:10:00+05:30" })]) });
    renderApp("/processing");
    expect(await screen.findByText("Nothing is running and nothing is queued. The worker is idle.")).toBeInTheDocument();
    expect(screen.getByText(/refreshes every 15 seconds/)).toBeInTheDocument();
  });

  it("shows the server's reason when the jobs cannot be loaded", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /processing": () => new Response(JSON.stringify({ detail: "The database is not reachable." }), { status: 503 }) });
    renderApp("/processing");
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is not reachable.");
  });
});

describe("progress on the file panel", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => vi.unstubAllGlobals());

  const BOOK = { id: 7, kind: "chargesheet", file_name: "synthetic-446.pdf", sha256: "a".repeat(64), page_count: 446, size_bytes: 1000, uploaded_at: "2026-12-01T10:00:00+05:30", uploaded_by: "reviewer", state: "processing", received_on: null, for_charge_sheet_id: null, for_report: null, finished_at: null, finished_by: null };
  const routes = (jobs: ProcessingJob[]) => ({
    "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "t" },
    "GET /cases/1": { ...CASE, books: [BOOK] },
    "GET /cases/1/check-summary": { checks: [], clean: true },
    "GET /processing": answer(jobs),
  });

  it("while the file is being read, Continue processing and Mark finished are hidden and the progress is shown in their place", async () => {
    stubApi(routes([job({})]));
    renderApp("/cases/1");
    const panel = await screen.findByRole("article", { name: "File synthetic-446.pdf" });
    const working = await within(panel).findByRole("region", { name: "Progress of this file" });
    expect(working).toHaveTextContent("Reading the file.");
    expect(working).toHaveTextContent("38.2%");
    expect(working).toHaveTextContent("Reading every page twice: 212 of 446 pages (47.5%)");
    expect(within(working).getByRole("link", { name: /Processing screen/ })).toHaveAttribute("href", "/processing");
    expect(within(panel).queryByRole("button", { name: "Continue processing" })).toBeNull();
    expect(within(panel).queryByRole("button", { name: "Mark finished" })).toBeNull();
    expect(within(panel).getByRole("button", { name: "Verify file" })).toBeInTheDocument();
  });

  it("with no job for the file the two buttons are there and no progress is shown", async () => {
    stubApi(routes([job({ book_id: 99 })]));
    renderApp("/cases/1");
    const panel = await screen.findByRole("article", { name: "File synthetic-446.pdf" });
    expect(await within(panel).findByRole("button", { name: "Continue processing" })).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: "Mark finished" })).toBeInTheDocument();
    expect(within(panel).queryByRole("region", { name: "Progress of this file" })).toBeNull();
  });
});
