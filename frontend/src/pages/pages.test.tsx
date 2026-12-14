import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";
import type { FactField, Issue, SegmentCode } from "../api/types";
import { groupIssues } from "./Issues";
import { fieldValue } from "./Parts";
import { BOTH_PLACES_NOTE } from "./Register";
import { DEV_EMBEDDER_BANNER, whyReturned } from "./Search";
import { PHYSICAL_NOTE } from "./Seizures";
import { groupCodes, SPAN_SHORTCUTS } from "./Spans";
import { supplementaryProblems } from "./Upload";

describe("rules of the screens (pure parts)", () => {
  it("a supplementary upload refuses to start without the report and the date received", () => {
    const file = new File(["%PDF-1.4"], "x.pdf", { type: "application/pdf" });
    expect(supplementaryProblems("", "", file)).toEqual(["Choose the report these documents are for.", "Give the date the documents were received."]);
    expect(supplementaryProblems("1", "", file)).toEqual(["Give the date the documents were received."]);
    expect(supplementaryProblems("", "2003-05-02", file)).toEqual(["Choose the report these documents are for."]);
    expect(supplementaryProblems("1", "2003-05-02", null)).toEqual(["Choose the PDF file."]);
    expect(supplementaryProblems("1", "2003-05-02", file)).toEqual([]);
  });

  it("a search hit always says why it was returned, with the score of each part", () => {
    expect(whyReturned({ dense: { rank: 1, score: 0.3493 }, keyword: { rank: 2, score: 4.543 }, exact: { matched: ["984100"] } })).toEqual([
      "exact match of “984100”",
      "keyword match: rank 2, score 4.543",
      "similarity of the text: rank 1, score 0.3493",
    ]);
    expect(whyReturned({ dense: { rank: 3, score: 0.21 } })).toEqual(["similarity of the text: rank 3, score 0.21"]);
    expect(whyReturned({})).toEqual([]);
  });

  it("fixed wording required by the design rules", () => {
    expect(DEV_EMBEDDER_BANNER).toBe("Development embedder in use: it matches shared words and spellings, not meaning.");
    expect(PHYSICAL_NOTE).toBe("A CD, pen drive or floppy is a physical object; its contents are never opened.");
    expect(BOTH_PLACES_NOTE).toMatch(/counted once/);
    expect(BOTH_PLACES_NOTE).toMatch(/not an error/);
    expect(BOTH_PLACES_NOTE).not.toMatch(/duplicate/i);
  });

  it("groups segment codes as M and X", () => {
    const code = (c: string, family: string, side: string): SegmentCode => ({ code: c, family, side, name: c, part_nos: null, is_required: false, in_form_column: false });
    const groups = groupCodes([code("M01", "M", "report"), code("M33", "M", "report"), code("X99", "X", "report"), code("M02", "M", "report")]);
    expect(groups.map((g) => g.codes.map((c) => c.code))).toEqual([["M01", "M33", "M02"], ["X99"]]);
  });

  it("documents a shortcut for each common span action", () => {
    const text = SPAN_SHORTCUTS.map((s) => s.does).join(" | ");
    for (const word of ["Confirm", "Delete", "Edit", "New span", "confirmation"]) expect(text).toContain(word);
  });

  it("groups issues by file and page, keeping the server's order", () => {
    const issue = (id: number, book: number | null, page: number | null): Issue => ({
      id, kind: "k", severity: "high", status: "open", description: "", details: null, book_id: book, file_name: book ? `b${book}.pdf` : null, page_id: page, file_page: page,
      span_id: null, charge_sheet_id: null, created_at: "", created_by: null, resolved_by: null, resolved_at: null, resolution_note: null, disagreement_id: null,
    });
    const groups = groupIssues([issue(1, 1, 6), issue(2, 1, 7), issue(3, 1, 6), issue(4, null, null)]);
    expect(groups.map((g) => g.issues.map((i) => i.id))).toEqual([[1, 3], [2], [4]]);
  });

  it("an empty field of the add-value form is left out, not filled with a default", () => {
    const f = (type: string): FactField => ({ name: "x", type, nullable: true });
    expect(fieldValue(f("text"), "  ")).toBeUndefined();
    expect(fieldValue(f("integer"), "12")).toBe(12);
    expect(fieldValue(f("boolean"), "false")).toBe(false);
    expect(fieldValue(f("date"), "2002-12-10")).toBe("2002-12-10");
    expect(fieldValue(f("numeric"), "559419.44")).toBe("559419.44");
  });
});

// ---------------------------------------------------------------- the app against a stubbed API
const user = demoUser;
const CASES = [{ id: 1, label: "SYNTHETIC CASE", court: null, notes: null, created_at: "2026-11-30T21:26:09+05:30", books: 2, pages: 15, reports: 1, open_issues: 3 }];
const BOARD = {
  codes: [{ code: "M05", name: "Complaint", part_nos: [5], in_form_column: false }],
  reports: [{ id: 1, label: "CS 116/02", report_type: "original", report_date: "2002-12-10", known_from_summary_only: false }],
  cells: [],
  counts: {},
  expected_cells: 1,
  decided_cells: 0,
  to_be_decided: 1,
};
const CODES = { codes: [], statuses: [{ status: "MISFILED", needs_span: "any", needs_other_cs: true }, { status: "MISSING", needs_span: "no", needs_other_cs: false }] };

describe("the app", () => {
  beforeEach(() => setCsrfToken(null));
  afterEach(() => vi.unstubAllGlobals());

  it("goes to the sign-in page when the server says 401", async () => {
    stubApi({ "GET /auth/me": () => new Response(JSON.stringify({ detail: "Please sign in." }), { status: 401 }) });
    renderApp("/cases");
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("User name")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("goes back to sign-in when a later request answers 401 (session ended)", async () => {
    stubApi({ "GET /auth/me": { user: user("reader"), csrf_token: "t" }, "GET /cases": () => new Response(JSON.stringify({ detail: "Please sign in." }), { status: 401 }) });
    renderApp("/cases");
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("forces the change-password screen when the user must change their password", async () => {
    stubApi({ "GET /auth/me": { user: user("reviewer", true), csrf_token: "t" }, "GET /cases": CASES });
    renderApp("/cases");
    expect(await screen.findByRole("heading", { name: "Change password" })).toBeInTheDocument();
    expect(screen.getByText("You must change your password before doing anything else.")).toBeInTheDocument();
    expect(screen.queryByText("SYNTHETIC CASE")).toBeNull();
  });

  it("hides write controls from a reader and shows them to a reviewer", async () => {
    stubApi({ "GET /auth/me": { user: user("reader"), csrf_token: "t" }, "GET /cases": CASES });
    const first = renderApp("/cases");
    expect(await screen.findByRole("link", { name: "SYNTHETIC CASE" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New case" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Administration" })).toBeNull();
    first.unmount();

    stubApi({ "GET /auth/me": { user: user("reviewer"), csrf_token: "t" }, "GET /cases": CASES });
    renderApp("/cases");
    expect(await screen.findByRole("button", { name: "New case" })).toBeInTheDocument();
  });

  it("status board: an undecided cell says “to decide”; a refused status shows the database's reason and rule", async () => {
    const calls = stubApi({
      "GET /auth/me": { user: user("reviewer"), csrf_token: "csrf-1" },
      "GET /cases/1": CASE,
      "GET /cases/1/status-board": BOARD,
      "GET /segment-codes": CODES,
      "PUT /reports/1/status/M05": () =>
        new Response(JSON.stringify({ detail: 'new row for relation "segment_status" violates check constraint "segment_status_check"', rule: "segment_status_check" }), { status: 409 }),
    });
    const u = userEvent.setup();
    renderApp("/cases/1/status");
    const cell = await screen.findByRole("gridcell", { name: "M05 Complaint, CS 116/02: to decide" });
    expect(screen.queryByText("MISSING")).toBeNull();
    act(() => cell.focus());
    await u.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog");
    await u.click(await screen.findByRole("radio", { name: /MISFILED/ }));
    await u.click(screen.getByRole("button", { name: "Save status" }));
    await waitFor(() => expect(dialog).toHaveTextContent("Rule: segment_status_check"));
    expect(dialog).toHaveTextContent('violates check constraint "segment_status_check"');
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.headers["X-CSRF-Token"]).toBe("csrf-1");
    expect(put?.body).toEqual({ status: "MISFILED", other_charge_sheet_id: null, note: null });
    await u.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("search: shows the development-embedder banner when the response says semantic is false, and the score of every hit", async () => {
    stubApi({
      "GET /auth/me": { user: user("reader"), csrf_token: "t" },
      "GET /cases/1": CASE,
      "GET /segment-codes": CODES,
      "GET /cases/1/search": {
        question: "cheque", mode: "hybrid", embedder: "hashing-v1", semantic: false,
        hits: [{ chunk_id: "c1", book_id: 2, page_start: 1, page_end: 1, text: "Original Cheque No. 984100 <b>not markup</b>", header: null, segment_code: "M33", segment_name: "Police handover of additional documents", charge_sheet_id: null,
          report_label: null, ocr_engine: "pdftext", ocr_confidence: "100.00", ocr_uncertain: false, file_name: "synthetic-supplementary.pdf", book_kind: "supplementary", score: 0.0164,
          score_parts: { dense: { rank: 1, score: 0.3493 } }, citation: "(synthetic-supplementary.pdf, p. 1)" }],
        searched: { keyword_terms: ["cheque"], exact_terms: [], filters: {} },
      },
    });
    const { container } = renderApp("/cases/1/search?q=cheque");
    expect(await screen.findByText(DEV_EMBEDDER_BANNER)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "(synthetic-supplementary.pdf, p. 1)" })).toHaveAttribute("href", "/cases/1/books/2/pages/1");
    expect(screen.getByText(/similarity of the text: rank 1, score 0.3493/)).toBeInTheDocument();
    expect(screen.getByText(/Original Cheque No. 984100 <b>not markup<\/b>/)).toBeInTheDocument();
    expect(container.querySelector(".hit b")).toBeNull();
  });
});
