/** The merged charge sheet tables (D-47). All data here is SYNTHETIC. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import { clearPrefs } from "../lib/prefs";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";

const NOS = ["150/02", "33/03", "12/04", "40/05", "7/06"];
const sheet = (i: number) => ({
  charge_sheet_id: i + 1, label: `CS ${NOS[i]}`, report_no: NOS[i], report_type: i === 0 ? "original" : "supplementary", type_word: i === 0 ? "main" : "supplementary",
  report_date: `200${i + 2}-03-24`, ord: i + 1, counts: true, known_from_summary_only: false, rows: { witness: 1 },
});
const at = (i: number, no: string, page: number, extra: Record<string, unknown> = {}) => ({
  charge_sheet_id: i + 1, label: `CS ${NOS[i]}`, report_no: NOS[i], report_type: "x", report_date: null, ord: i + 1, no_in_sheet: no, name_as_written: "K. Synthdesai", row_id: 100 * i + page,
  book_id: i + 1, file_name: `synthetic-cs-${i + 1}.pdf`, page, printed_page: i === 0 ? "208" : null, value_as_written: `${no}. K. Synthdesai, Manager`, confirmed_by: null,
  fields: { role: i === 0 ? "Manager" : "Retired manager" }, ...extra,
});
const FIELDS = [{ name: "role", label: "Role" }, { name: "pw_no", label: "PW no." }];
const line = (over: Record<string, unknown>) => ({
  merge_key: "person:1", person_id: 1, name: "Kiran Synthdesai", named_in: 5, sheets_in_fir: 5, first_ord: 1, last_ord: 5, fields: { role: "Retired manager" }, differing_fields: ["role"],
  appearances: [at(0, "45", 212), at(1, "3", 14), at(2, "3", 9), at(3, "1", 7), at(4, "2", 5)], changes: [], not_linked: false, ...over,
});
const table = (n: number, lines: unknown[]) => ({
  part: "witness", title: "Witnesses", fields: FIELDS, fir_id: 3, parts: [], lines,
  firs: [{ fir_id: 3, fir_no: "101/2002", sheets_counted: n, single: n <= 1, charge_sheets: NOS.slice(0, n).map((_, i) => sheet(i)) }],
});

describe("merged charge sheets", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("a witness of five charge sheets is one line: how many name him, his number in each, and the file and page in each", async () => {
    stubApi({
      "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" },
      "GET /cases/1": CASE,
      "GET /cases/1/master/witness": table(5, [
        line({}),
        line({ merge_key: "person:2", person_id: 2, name: "Rajesh Synthkulkarni", named_in: 1, first_ord: 2, last_ord: 2, differing_fields: [], appearances: [at(1, "1", 14)],
          changes: ["New in CS 33/03", "Not named in CS 12/04, CS 40/05, CS 7/06"] }),
      ]),
    });
    const u = userEvent.setup();
    renderApp("/cases/1/merged/witness");
    const t = await screen.findByRole("table", { name: "Merged table: Witnesses" });
    const row = within(t).getByRole("rowheader", { name: "Kiran Synthdesai" }).closest("tr") as HTMLElement;
    expect(row).toHaveTextContent("5 of 5");
    const head = within(t).getAllByRole("columnheader").map((h) => h.textContent);
    expect(head).toEqual(expect.arrayContaining(NOS.map((n) => `CS ${n}`)));                                          // a column for each charge sheet
    const cell = (n: string) => row.children[head.indexOf(`CS ${n}`)];
    expect(NOS.map((n) => cell(n)?.textContent?.trim())).toEqual(["no. 45 file p. 212", "no. 3 file p. 14", "no. 3 file p. 9", "no. 1 file p. 7", "no. 2 file p. 5"]);
    expect(within(row).getByRole("link", { name: "file p. 212" })).toHaveAttribute("href", "/cases/1/books/1/pages/212");
    expect(within(row).getByRole("link", { name: "file p. 14" })).toHaveAttribute("href", "/cases/1/books/2/pages/14");
    expect(within(row).getByText("differs between charge sheets")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Charge sheets merged here" })).toHaveTextContent("CS 150/02 main");
    expect(within(t).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(expect.arrayContaining(["Named in", "Role", "PW no."]));      // an empty field is a column too

    await u.selectOptions(screen.getByLabelText("Show"), "Only changes");
    expect(within(screen.getByRole("table", { name: "Merged table: Witnesses" })).getAllByRole("rowheader").map((x) => x.textContent)).toEqual(["Rajesh Synthkulkarni"]);
    await u.selectOptions(screen.getByLabelText("Show"), "Named in every charge sheet");
    await u.click(screen.getByRole("button", { name: "Kiran Synthdesai" }));
    const d = await screen.findByRole("dialog", { name: "Kiran Synthdesai" });
    expect(d).toHaveTextContent("Named in 5 of 5 charge sheets of this FIR");
    const full = within(d).getByRole("table", { name: "Kiran Synthdesai: in each charge sheet" });
    expect(within(full).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Field", ...NOS.map((n) => `CS ${n}`)]);
    expect(full).toHaveTextContent("printed page 208");
    expect(full).toHaveTextContent("Retired manager");
  });

  it("one charge sheet: the same table with all its fields, no filters about charge sheets, and the lines shown can be kept as CSV", async () => {
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" },
      "GET /cases/1": CASE,
      "GET /cases/1/master/accused": { ...table(1, [line({ named_in: 1, sheets_in_fir: 1, last_ord: 1, differing_fields: [], fields: { role: "Manager" }, appearances: [at(0, "62", 41), at(0, "69", 42)] })]), part: "accused" },
      "POST /cases/1/export/master.csv": {},
    });
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
    const u = userEvent.setup();
    renderApp("/cases/1/merged");
    const t = await screen.findByRole("table", { name: "Merged table: Accused" });
    expect(screen.getByText(/This FIR has one charge sheet, so every field is filled from it/)).toBeInTheDocument();
    const row = within(t).getByRole("rowheader", { name: "Kiran Synthdesai" }).closest("tr") as HTMLElement;
    expect(row).toHaveTextContent("1 of 1");
    expect(row).toHaveTextContent("CS 150/02 (no. 62, 69)");                        // listed twice in one charge sheet: one line, both numbers, both pages
    expect(within(row).getByRole("link", { name: "file p. 42" })).toBeInTheDocument();
    expect(within(t).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(expect.arrayContaining(["Role", "PW no."]));
    expect(screen.queryByLabelText("Show")).toBeNull();
    await u.click(screen.getByRole("button", { name: "CSV" }));
    await waitFor(() => expect(calls.find((c) => c.path.endsWith("/export/master.csv"))?.body).toEqual({ part: "accused", fir_id: 3, keys: ["person:1"], selection: "all" }));
  });

  it("a case without a charge sheet says so", async () => {
    stubApi({
      "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" },
      "GET /cases/1": CASE,
      "GET /cases/1/master/accused": { part: "accused", title: "Accused", fields: FIELDS, firs: [], fir_id: null, lines: [], parts: [] },
    });
    renderApp("/cases/1/merged");
    expect(await screen.findByText(/No charge sheet has been read for this case yet/)).toBeInTheDocument();
  });
});
