/** Saying which charge sheets a file holds (D-48): at upload, and to correct a file later. All data here is SYNTHETIC. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as ep from "../api/endpoints";
import { setCsrfToken } from "../api/client";
import { emptyRow, sheetProblems, toSaid } from "../components/ChargeSheetsForm";
import { clearPrefs } from "../lib/prefs";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";

const REPORT = { id: 1, label: "CS 146/02", report_type: "original", fir_no: "I-119/2002", extents: [], number_variants: [] };
const BOOK = { id: 8, case_id: 1, kind: "chargesheet", file_name: "synthetic-B1.pdf", page_count: 18, state: "review", sha256: "0".repeat(64) };

describe("charge sheets of a file", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("the rows are checked in plain words before anything is sent", () => {
    const row = (over: object) => ({ ...emptyRow("supplementary", "I-119/2002"), name: "33/03", ...over });
    expect(sheetProblems([row({})], null)).toEqual([]);
    expect(sheetProblems([row({ name: " " })], null)[0]).toContain("give its number, or a name");
    expect(sheetProblems([row({ start_page: "1", end_page: "15" }), row({ name: "110/03", start_page: "15" })], 18)).toEqual(["Page 15 is given to two charge sheets."]);
    expect(sheetProblems([row({ end_page: "99" })], 18)).toEqual(["“33/03”: check the pages (the file has 18)."]);
    expect(toSaid([row({ start_page: "16" })])).toEqual([{ name: "33/03", kind: "supplementary", report_date: null, fir_no: "I-119/2002", start_page: 16, end_page: null }]);
  });

  it("upload: two charge sheets in one file are said with their pages and go with the file", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "c" }, "GET /cases/1": { ...CASE, reports: [REPORT] } });
    const sent = vi.spyOn(ep, "uploadChargeSheet").mockResolvedValue({ id: 9, page_count: 18, job_id: 3 });
    const u = userEvent.setup();
    renderApp("/cases/1/upload");
    await u.click(await screen.findByRole("button", { name: "Upload charge sheet" }));
    expect(screen.getByRole("radio", { name: /Automatic/ })).toBeChecked();                                      // automatic unless the person wants to say it
    await u.click(screen.getByRole("radio", { name: /I will say it myself/ }));
    const one = screen.getByRole("group", { name: "Charge sheet 1" });
    expect(within(one).getByLabelText("Kind")).toHaveValue("supplementary");
    expect(within(one).getByLabelText("FIR number")).toHaveValue("I-119/2002");                                  // the case's one FIR is filled in
    await u.upload(screen.getByLabelText("PDF files"), new File(["x"], "B1.pdf", { type: "application/pdf" }));
    await u.click(screen.getByRole("button", { name: "Start upload" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Charge sheet 1: give its number");
    expect(sent).not.toHaveBeenCalled();
    await u.type(within(one).getByLabelText("Number or name (required)"), "179/03");
    await u.type(within(one).getByLabelText("To file page"), "15");
    await u.click(screen.getByRole("button", { name: /Another charge sheet in this file/ }));
    const two = screen.getByRole("group", { name: "Charge sheet 2" });
    await u.type(within(two).getByLabelText("Number or name (required)"), "110/03");
    await u.type(within(two).getByLabelText("From file page"), "16");
    await u.click(screen.getByRole("button", { name: "Start upload" }));
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    expect(sent.mock.calls[0]![3]).toEqual([
      { name: "179/03", kind: "supplementary", report_date: null, fir_no: "I-119/2002", start_page: null, end_page: 15 },
      { name: "110/03", kind: "supplementary", report_date: null, fir_no: "I-119/2002", start_page: 16, end_page: null },
    ]);
  });

  it("upload: all the charge sheet PDFs at once, automatic, each sent as its own file and one refused file does not stop the others", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "c" }, "GET /cases/1": { ...CASE, reports: [REPORT] } });
    const sent = vi.spyOn(ep, "uploadChargeSheet").mockImplementation((_c, f) => (f.name === "B5.pdf" ? Promise.reject(new Error("already uploaded")) : Promise.resolve({ id: 9, page_count: 18, job_id: 3 })));
    const u = userEvent.setup();
    renderApp("/cases/1/upload");
    await u.click(await screen.findByRole("button", { name: "Upload charge sheet" }));
    const pdf = (n: string) => new File(["x"], n, { type: "application/pdf" });
    await u.upload(screen.getByLabelText("PDF files"), ["B4.pdf", "B5.pdf", "B6.pdf", "B1.pdf"].map(pdf));
    expect(screen.getByRole("radio", { name: /Automatic/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /I will say it myself/ })).toBeDisabled();
    await u.click(screen.getByRole("button", { name: "Start upload of 4 files" }));
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(4));
    expect(sent.mock.calls.map((c) => c[1].name)).toEqual(["B4.pdf", "B5.pdf", "B6.pdf", "B1.pdf"]);
    expect(sent.mock.calls.every((c) => c[3] === undefined)).toBe(true);                                         // nothing is said: ALIP works it out
    expect(await screen.findByText("B5.pdf was not uploaded.")).toBeInTheDocument();
  });

  it("a file already read is corrected: its present charge sheets are shown, changed and saved, with nothing read again", async () => {
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "c" },
      "GET /cases/1": { ...CASE, books: [BOOK], reports: [REPORT] },
      "GET /cases/1/check-summary": { checks: [], clean: true },
      "GET /books/8/charge-sheets": { book_id: 8, page_count: 18, charge_sheets: [{ name: "CS 179/03", kind: "original", report_date: null, fir_no: "I-119/2002", start_page: 1, end_page: 18, confirmed_by: null }] },
      "PUT /books/8/charge-sheets": { charge_sheets: [], pages_of_no_charge_sheet: [], moved: {} },
    });
    const u = userEvent.setup();
    renderApp("/cases/1?tab=reports");
    await u.click(await screen.findByRole("button", { name: "Charge sheets in a file" }));
    const d = await screen.findByRole("dialog", { name: "Charge sheets in a file" });
    expect(d).toHaveTextContent("Nothing is read again and nothing is charged");
    const one = await within(d).findByRole("group", { name: "Charge sheet 1" });
    expect(within(one).getByLabelText("Number or name (required)")).toHaveValue("CS 179/03");
    await u.selectOptions(within(one).getByLabelText("Kind"), "Supplementary charge sheet");
    await u.clear(within(one).getByLabelText("To file page"));
    await u.type(within(one).getByLabelText("To file page"), "15");
    await u.click(within(d).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      charge_sheets: [{ name: "CS 179/03", kind: "supplementary", report_date: null, fir_no: "I-119/2002", start_page: 1, end_page: 15 }],
    }));
  });
});
