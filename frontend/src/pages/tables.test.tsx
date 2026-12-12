/** Extracted records shown as tables, and the delete with a typed confirmation. All data here is SYNTHETIC. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import { clearPrefs } from "../lib/prefs";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";

const row = (id: number, label: string, extra: Record<string, unknown> = {}) => ({
  id, label, court: null, notes: null, created_at: "2026-11-30T21:26:09+05:30", books: 1, pages: 12, reports: 1, open_issues: 0, created_by: "reviewer",
  fir_numbers: null, police_stations: null, files_finished: 0, files_processing: 0, files_failed: 0, last_activity: null, ...extra,
});

describe("tables of records", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("cases: a table with FIR number and police station, searched by FIR, filtered by state, opened by a click on the row", async () => {
    stubApi({
      "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" },
      "GET /cases": [
        row(1, "SYNTHETIC CASE A", { fir_numbers: "116/02", police_stations: "Synthetic PS", open_issues: 3, files_finished: 1 }),
        row(2, "SYNTHETIC CASE B", { books: 0, pages: 0, reports: 0 }),
      ],
      "GET /cases/2": { ...CASE, id: 2, label: "SYNTHETIC CASE B", reports: [] },
      "GET /cases/2/check-summary": { checks: [], clean: true },
    });
    const u = userEvent.setup();
    renderApp("/cases");
    const table = await screen.findByRole("table", { name: "Cases you can open" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Case", "FIR number", "Police station", "Court", "Files", "Pages", "Reports", "Open issues", "Last activity"]);
    const a = within(table).getByRole("link", { name: "SYNTHETIC CASE A" }).closest("tr") as HTMLElement;
    expect(within(a).getByText("116/02")).toHaveClass("is-mono");
    expect(within(a).getByText("1 finished")).toHaveClass("badge-ok");
    expect(within(a).getByRole("link", { name: "3" })).toHaveAttribute("href", "/cases/1/issues");
    const b = within(table).getByRole("link", { name: "SYNTHETIC CASE B" }).closest("tr") as HTMLElement;
    expect(within(b).getByText("no file yet")).toBeInTheDocument();
    expect(within(b).getAllByText("not stated").length).toBeGreaterThanOrEqual(3); // FIR, police station, court: dashes

    await u.type(screen.getByRole("searchbox", { name: "Search by label, FIR number, court or police station" }), "116/02");
    expect(screen.getAllByRole("rowheader")).toHaveLength(1);
    await u.clear(screen.getByRole("searchbox"));
    await u.selectOptions(screen.getByLabelText("Show"), "No file uploaded yet");
    expect(screen.getAllByRole("rowheader").map((c) => c.textContent)).toEqual(["SYNTHETIC CASE B"]);
    expect(screen.getByRole("button", { name: "Remove the filter No file uploaded yet" })).toBeInTheDocument();

    await u.click(within(screen.getAllByRole("row")[1]!).getByText("no file yet"));
    expect(await screen.findByRole("heading", { name: "Case overview" })).toBeInTheDocument();
  });

  it("parts: the values of a part are a table with readable headings, a source-page link and who read and confirmed each row", async () => {
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-7" },
      "GET /cases/1": CASE,
      "GET /facts/tables": [
        { table: "accused", part: "Part 11: Accused", fields: [{ name: "name_as_written", type: "text", nullable: false }, { name: "father_name", type: "text", nullable: true }, { name: "is_absconding", type: "boolean", nullable: true }, { name: "serial_no", type: "integer", nullable: true }] },
      ],
      "GET /cases/1/facts/accused": [
        { id: 5, span_id: 2, book_id: 1, page_ref: 4, region: "full", value_as_written: "1. Synthetic Person A s/o Synthetic B", value_normalised: null, confidence: "0.900", created_by: "rule:accused_rows", confirmed_by: null,
          confirmed_at: null, superseded_by: null, file_name: "synthetic-bundle.pdf", report_label: "CS 116/02", name_as_written: "Synthetic Person A", father_name: null, is_absconding: false, serial_no: 1 },
        { id: 6, span_id: 2, book_id: 1, page_ref: 5, region: "full", value_as_written: "2. Synthetic Person C", value_normalised: null, confidence: null, created_by: "llm:synthetic-model", confirmed_by: "reviewer",
          confirmed_at: "2026-11-30T10:00:00+05:30", superseded_by: null, file_name: "synthetic-bundle.pdf", report_label: "CS 116/02", name_as_written: "Synthetic Person C", father_name: "Synthetic D", is_absconding: true, serial_no: 2 },
      ],
      "POST /cases/1/facts/accused/5/confirm": { id: 5 },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/parts/accused");
    const table = await screen.findByRole("table", { name: "Values of Part 11: Accused" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Source page", "As written on the page", "Name as written", "Father name", "Absconding", "Serial no.", "Report", "Read by", "Confirmed by", "Actions",
    ]);
    const [, first, second] = within(table).getAllByRole("row") as [HTMLElement, HTMLElement, HTMLElement];
    expect(within(first).getByRole("link", { name: "file p. 4" })).toHaveAttribute("href", "/cases/1/books/1/pages/4");
    expect(within(first).getByText("Rule")).toHaveClass("badge-neutral");
    expect(within(first).getByText("not confirmed")).toHaveClass("badge-pending");
    expect(within(first).getByText("not stated")).toBeInTheDocument(); // the father's name was not read: a dash, nothing invented
    expect(within(first).getByText("No")).toBeInTheDocument();
    expect(within(second).getByText("Language model")).toHaveClass("badge-ai");
    expect(within(second).getByText("reviewer")).toHaveClass("badge-ok");
    expect(within(second).queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(table.textContent).not.toMatch(/null|undefined/);

    await u.click(screen.getByRole("button", { name: /^Serial no\./ }));
    await u.click(screen.getByRole("button", { name: /^Serial no\./ }));
    expect(within(within(table).getAllByRole("row")[1]!).getByText("Synthetic Person C")).toBeInTheDocument();

    await u.click(screen.getByLabelText("Only values still to confirm"));
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    await u.click(within(table).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.path).toBe("/api/v1/cases/1/facts/accused/5/confirm"));
    expect(calls.find((c) => c.method === "POST")?.headers["X-CSRF-Token"]).toBe("csrf-7");
    expect(await screen.findByText("Value confirmed")).toBeInTheDocument();
  });

  it("seizure list: items of every memo in one table, with kind, original or xerox, numbers and source page", async () => {
    stubApi({
      "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" },
      "GET /cases/1": CASE,
      "GET /cases/1/supplied": [],
      "GET /cases/1/seizures": [
        {
          id: 1, memo_no: "PN-1", memo_date: "2002-09-13", memo_date_as_written: "13/09/2002", place: null, by_other_agency: null, seized_from_as_written: null, io_name: null, source_code: "M10", book_id: 1,
          page_ref: 7, evidence_text: null, created_by: "rule:seizure_memo", confirmed_by: null, file_name: "synthetic-bundle.pdf", reports: [],
          items: [
            { id: 1, seizure_id: 1, item_no_as_written: "1", description: "Cheque No. 984100 (synthetic)", item_kind: "cheque", kind_name: "Cheque", copy_kind: "xerox", copy_kind_evidence: "Xerox copy", quantity: null,
              item_date: null, amount: "5000.00", pages_stated: null, book_id: 1, page_ref: 7, span_id: 3, is_not_specified: false, created_by: "rule:seizure_item", confirmed_by: null,
              identifiers: [{ kind: "cheque", as_written: "984100", normalised: "984100" }], physical: null },
          ],
        },
      ],
    });
    const u = userEvent.setup();
    renderApp("/cases/1/seizures");
    // the screen opens memo by memo: each memo is a block of its own with the items seized under it
    const memo = await screen.findByRole("article", { name: "Seizure memo PN-1" });
    expect(within(memo).getByText("Cheque No. 984100 (synthetic)")).toBeInTheDocument();
    expect(within(memo).getByText("1 item")).toBeInTheDocument();
    expect(within(memo).getAllByRole("link", { name: "(synthetic-bundle.pdf, p. 7)" })[0]).toHaveAttribute("href", "/cases/1/books/1/pages/7");
    await u.click(screen.getByRole("tab", { name: "All seized items 1" }));
    const table = await screen.findByRole("table", { name: "Seized items, as written in the seizure memos" });
    const line = within(table).getByRole("rowheader", { name: "Cheque No. 984100 (synthetic)" }).closest("tr") as HTMLElement;
    expect(within(line).getByText("Cheque")).toBeInTheDocument();           // the kind is a plain word; no M33 letter code is shown
    expect(within(line).getByText("xerox")).toHaveClass("badge-info");
    expect(within(line).getByText("984100")).toBeInTheDocument();
    expect(within(line).getByRole("link", { name: "file p. 7" })).toHaveAttribute("href", "/cases/1/books/1/pages/7");
    expect(within(table).queryByRole("columnheader", { name: /Physical object/ })).toBeNull(); // no physical object in this case: the column is off
    await u.click(screen.getByRole("tab", { name: "Seizure memos 1" }));
    const memos = await screen.findByRole("table", { name: "Seizure memos read from the charge sheet" });
    expect(within(memos).getByRole("rowheader", { name: "PN-1" })).toBeInTheDocument();
    expect(within(memos).getByText("written “13/09/2002”")).toBeInTheDocument();
  });

  it("delete case: administrators only, and only after the exact label is typed; the label is what is sent", async () => {
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("administrator"), csrf_token: "csrf-8" },
      "GET /cases/1": CASE,
      "GET /cases/1/check-summary": { checks: [{ check: "check_x", rows_found: 0, core: true, meaning: "Synthetic check" }], clean: true },
      "GET /cases": [],
      "POST /cases/1/delete": { deleted: "SYNTHETIC CASE", files_deleted: 0, rows_removed: {} },
    });
    const u = userEvent.setup();
    renderApp("/cases/1");
    await u.click(await screen.findByRole("button", { name: "Delete case" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete the case “SYNTHETIC CASE”" });
    const confirm = within(dialog).getByRole("button", { name: "Delete the whole case" });
    expect(confirm).toBeDisabled();
    await u.type(within(dialog).getByLabelText(/Type the case label exactly to confirm/), "synthetic case");
    expect(confirm).toBeDisabled();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await u.clear(within(dialog).getByLabelText(/Type the case label exactly to confirm/));
    await u.type(within(dialog).getByLabelText(/Type the case label exactly to confirm/), "SYNTHETIC CASE");
    await u.click(confirm);
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ confirm: "SYNTHETIC CASE" }));
    expect(calls.find((c) => c.method === "POST")?.headers["X-CSRF-Token"]).toBe("csrf-8");
    expect(await screen.findByRole("heading", { name: "Cases" })).toBeInTheDocument();
  });

  it("a reviewer has no Delete case button", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "t" }, "GET /cases/1": CASE, "GET /cases/1/check-summary": { checks: [], clean: true } });
    renderApp("/cases/1");
    expect(await screen.findByRole("heading", { name: "Case overview" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete case" })).toBeNull();
    expect(screen.getByRole("link", { name: /Upload the charge sheet/ })).toHaveAttribute("href", "/cases/1/upload");
  });
});
