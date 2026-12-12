/** The Overview dashboard, rendered from stubbed answers of GET /overview. All data here is SYNTHETIC. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import type { Overview } from "../api/types";
import { clearPrefs } from "../lib/prefs";
import { demoUser, renderApp, stubApi } from "../test/stub";

const EMPTY: Overview = {
  totals: { cases: 0, files: 0, pages: 0, reports: 0, open_issues: 0, open_high_issues: 0, spans_to_confirm: 0, pages_unlabelled: 0, boundaries_to_confirm: 0, probable_matches: 0, items_not_supplied: 0, seized_items: 0 },
  files_by_state: [],
  jobs_by_status: [],
  issues_by_kind: [],
  recent_jobs: [],
  files_waiting_for_review: [],
  recent_cases: [],
  language_model: { enabled: false, model: null, calls_last_24h: 0 },
};

const ONE_CASE: Overview = {
  totals: { cases: 1, files: 2, pages: 1515, reports: 3, open_issues: 7, open_high_issues: 2, spans_to_confirm: 4, pages_unlabelled: 0, boundaries_to_confirm: 1, probable_matches: 0, items_not_supplied: 3, seized_items: 9 },
  files_by_state: [
    { state: "finished", n: 1 },
    { state: "review", n: 1 },
  ],
  jobs_by_status: [{ status: "waiting_review", n: 1 }],
  issues_by_kind: [{ kind: "ocr_digit_disagreement", severity: "high", n: 2 }],
  recent_jobs: [{ id: 4, kind: "process_book", status: "waiting_review", stage: "chunks", case_id: 1, case_label: "SYNTHETIC CASE", book_id: 1, file_name: "synthetic-bundle.pdf", created_by: "reviewer", created_at: "2026-11-30T10:00:00+05:30", finished_at: null, last_error: null }],
  files_waiting_for_review: [{ id: 1, case_id: 1, case_label: "SYNTHETIC CASE", file_name: "synthetic-bundle.pdf", kind: "chargesheet", page_count: 12, state: "review", uploaded_at: "2026-11-30T09:00:00+05:30", spans_unconfirmed: 4, open_issues: 7 }],
  recent_cases: [{ id: 1, label: "SYNTHETIC CASE", court: null, created_at: "2026-11-30T08:00:00+05:30", files: 2, last_activity: "2026-11-30T10:00:00+05:30" }],
  language_model: { enabled: true, model: "synthetic-model-name", calls_last_24h: 12 },
};

describe("Overview", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("is the first screen: a fresh system guides a reviewer to create a case, and invents no numbers", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "t" }, "GET /overview": EMPTY });
    const u = userEvent.setup();
    const { container } = renderApp("/");
    expect(await screen.findByRole("heading", { name: "No case yet. Start with the first one." })).toBeInTheDocument();
    expect(screen.getByText("Create a case", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText("Upload the charge sheet PDF")).toBeInTheDocument();
    expect(container.querySelector(".kpi")).toBeNull(); // no tiles of zeroes
    expect(screen.getByText("switched off")).toHaveClass("badge-neutral");
    await u.click(screen.getByRole("button", { name: "Create a case" }));
    expect(await screen.findByRole("dialog", { name: "New case" })).toBeInTheDocument();
  });

  it("tells a reader with no case to ask an administrator, and offers no create button", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /overview": EMPTY });
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "No case is open to you yet" })).toBeInTheDocument();
    expect(screen.getByText(/Ask an administrator to add you to a case/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create a case|New case/ })).toBeNull();
  });

  it("shows the counts as returned, and links each waiting item to the screen where it is settled", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "t" }, "GET /overview": ONE_CASE });
    renderApp("/");
    // D-31: the tile counts what needs a person (2); the other 5 open issues are findings about the papers, for reading
    const issues = await screen.findByRole("link", { name: /Need a person/ });
    expect(issues).toHaveTextContent("2");
    expect(issues).toHaveTextContent("5 findings for reading");
    expect(issues).toHaveAttribute("href", "/cases/1/issues");
    expect(screen.getByText("1,515 pages")).toBeInTheDocument();

    const attention = screen.getByRole("region", { name: "Needs your attention" });
    expect(within(attention).getByText("7 waiting")).toHaveClass("badge-warn"); // 2 issues that need a person + 1 boundary + 4 labels
    expect(within(attention).getByRole("link", { name: /4\s*labels that need a person/ })).toHaveAttribute("href", "/cases/1/spans?show=unconfirmed");
    expect(within(attention).getByRole("link", { name: /1\s*report boundaries to check/ })).toHaveAttribute("href", "/cases/1?tab=reports");
    // a count of zero is shown, but is not a link
    expect(within(attention).queryByRole("link", { name: /probable tally matches/ })).toBeNull();
    expect(within(attention).getByText("probable tally matches to confirm or reject")).toBeInTheDocument();

    const files = screen.getByRole("table", { name: "Files waiting for review" });
    expect(within(files).getByRole("link", { name: "synthetic-bundle.pdf" })).toHaveAttribute("href", "/cases/1/books/1/spans");
    expect(within(files).getByRole("link", { name: "7" })).toHaveAttribute("href", "/cases/1/issues?book=1");
    expect(within(files).getByText("Waiting for review")).toHaveClass("badge-warn");

    const states = screen.getByRole("region", { name: "Files by state" });
    expect(within(states).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Finished1", "Waiting for review1"]);

    const model = screen.getByRole("region", { name: "Language model" });
    expect(within(model).getByText("switched on")).toHaveClass("badge-ai");
    expect(model).toHaveTextContent("synthetic-model-name");
    expect(model).toHaveTextContent("12 calls in the last 24 hours");

    expect(within(screen.getByRole("table", { name: "The last jobs" })).getByRole("link", { name: "4" })).toHaveAttribute("href", "/cases/1?tab=jobs#job-4");
    expect(within(screen.getByRole("table", { name: "Open issues by kind and severity" })).getByText("ocr digit disagreement")).toBeInTheDocument();
  });

  it("with several cases the totals are not links: the files table gives the way in", async () => {
    const two: Overview = { ...ONE_CASE, totals: { ...ONE_CASE.totals, cases: 2 }, recent_cases: [...ONE_CASE.recent_cases, { ...ONE_CASE.recent_cases[0]!, id: 2, label: "SECOND SYNTHETIC CASE" }] };
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /overview": two });
    renderApp("/");
    const attention = await screen.findByRole("region", { name: "Needs your attention" });
    expect(within(attention).queryAllByRole("link")).toHaveLength(0);
    expect(attention).toHaveTextContent("These counts cover all your cases.");
  });

  it("shows the server's reason and a way to try again when the overview cannot be loaded", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /overview": () => new Response(JSON.stringify({ detail: "The database is not reachable.", request_id: "req-1" }), { status: 503 }) });
    renderApp("/");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load the overview.");
    expect(alert).toHaveTextContent("The database is not reachable.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
