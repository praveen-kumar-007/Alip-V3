/** The reusable table. All rows here are SYNTHETIC. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { clearPrefs } from "../lib/prefs";
import { compareValues, DataTable, type Column } from "./DataTable";

interface Row {
  id: number;
  name: string;
  pages: number | null;
  court: string | null;
}

const ROWS: Row[] = [
  { id: 1, name: "Beta", pages: 120, court: "Sessions Court" },
  { id: 2, name: "alpha", pages: 9, court: null },
  { id: 3, name: "Gamma", pages: null, court: "Magistrate" },
];

const COLUMNS: Column<Row>[] = [
  { id: "name", header: "Case", value: (r) => r.name, rowHeader: true, fixed: true, cell: (r) => <a href={`/cases/${r.id}`}>{r.name}</a> },
  { id: "pages", header: "Pages", value: (r) => r.pages, align: "right" },
  { id: "court", header: "Court", value: (r) => r.court },
];

const names = () => screen.getAllByRole("rowheader").map((c) => c.textContent);
const many = (n: number): Row[] => Array.from({ length: n }, (_, i) => ({ id: i + 1, name: `Case ${String(i + 1).padStart(3, "0")}`, pages: i, court: null }));

describe("DataTable", () => {
  beforeEach(() => clearPrefs());

  it("shows a heading per column, the rows in the order given, a count, and a dash for an empty value", () => {
    render(<DataTable rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" noun="cases" />);
    expect(screen.getByRole("table", { name: "Synthetic cases" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Case", "Pages", "Court"]);
    expect(names()).toEqual(["Beta", "alpha", "Gamma"]);
    expect(screen.getByRole("status")).toHaveTextContent("3 cases");
    // null is never printed: a dash is drawn and "not stated" is read out
    expect(screen.queryByText(/null|undefined/)).toBeNull();
    expect(screen.getAllByText("not stated")).toHaveLength(2);
    expect(screen.getAllByText("—")).toHaveLength(2);
  });

  it("sorts on a click of the heading: ascending, descending, then back; numbers as numbers; empty values last", async () => {
    const u = userEvent.setup();
    render(<DataTable rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" />);
    const byName = screen.getByRole("button", { name: /^Case/ });
    await u.click(byName);
    expect(names()).toEqual(["alpha", "Beta", "Gamma"]); // capital letters do not decide the order
    expect(screen.getByRole("columnheader", { name: /^Case/ })).toHaveAttribute("aria-sort", "ascending");
    await u.click(byName);
    expect(names()).toEqual(["Gamma", "Beta", "alpha"]);
    expect(screen.getByRole("columnheader", { name: /^Case/ })).toHaveAttribute("aria-sort", "descending");
    await u.click(byName);
    expect(names()).toEqual(["Beta", "alpha", "Gamma"]);
    expect(screen.getByRole("columnheader", { name: /^Case/ })).toHaveAttribute("aria-sort", "none");

    const byPages = screen.getByRole("button", { name: /^Pages/ });
    await u.click(byPages);
    expect(names()).toEqual(["alpha", "Beta", "Gamma"]); // 9, 120, then the empty one
    await u.click(byPages);
    expect(names()).toEqual(["Beta", "alpha", "Gamma"]); // 120, 9, and the empty one still last
  });

  it("compares numbers written as text by their value", () => {
    expect(compareValues("file p. 9", "file p. 12")).toBeLessThan(0);
    expect(compareValues(null, "a")).toBeGreaterThan(0);
    expect(compareValues("", null)).toBe(0);
  });

  it("filters across every column, says how many are shown, and offers to clear a filter that matches nothing", async () => {
    const u = userEvent.setup();
    render(<DataTable rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" noun="cases" />);
    const box = screen.getByRole("searchbox", { name: "Filter these cases" });
    await u.type(box, "court");
    expect(names()).toEqual(["Beta"]);
    expect(screen.getByRole("status")).toHaveTextContent("1 of 3 cases");
    await u.clear(box);
    await u.type(box, "zzz");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("No cases match “zzz”.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Clear the filter" }));
    expect(names()).toHaveLength(3);
  });

  it("shows 25 rows a page, moves between pages, and lets the page size be changed", async () => {
    const u = userEvent.setup();
    render(<DataTable rows={many(60)} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" noun="cases" />);
    expect(names()).toHaveLength(25);
    const pager = screen.getByRole("navigation", { name: "Pages of the table" });
    expect(pager).toHaveTextContent("1–25 of 60 cases");
    expect(within(pager).getByRole("button", { name: /Previous/ })).toBeDisabled();
    await u.click(within(pager).getByRole("button", { name: /Next/ }));
    expect(names()[0]).toBe("Case 026");
    expect(pager).toHaveTextContent("26–50 of 60 cases");
    await u.click(within(pager).getByRole("button", { name: /Next/ }));
    expect(names()).toHaveLength(10);
    expect(within(pager).getByRole("button", { name: /Next/ })).toBeDisabled();
    await u.selectOptions(within(pager).getByLabelText("Rows per page"), "100");
    expect(names()).toHaveLength(60);
  });

  it("goes back to the first page when a filter is typed on a later page", async () => {
    const u = userEvent.setup();
    render(<DataTable rows={many(60)} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" noun="cases" />);
    await u.click(screen.getByRole("button", { name: /Next/ }));
    await u.type(screen.getByRole("searchbox"), "Case 00");
    expect(names()).toEqual(["Case 001", "Case 002", "Case 003", "Case 004", "Case 005", "Case 006", "Case 007", "Case 008", "Case 009"]);
  });

  it("says so when there is nothing to list", () => {
    render(<DataTable rows={[]} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" noun="cases" empty="No case has been created." />);
    expect(screen.getByText("No case has been created.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("opens a row on a click or on Enter, but leaves a link inside the row to do its own work", async () => {
    const u = userEvent.setup();
    const open = vi.fn();
    render(<DataTable rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" onRowClick={open} />);
    const row = screen.getAllByRole("row")[1]!;
    await u.click(within(row).getByText("120"));
    expect(open).toHaveBeenCalledTimes(1);
    expect(open.mock.calls[0]?.[0]).toMatchObject({ id: 1 });
    within(row)
      .getByRole("link", { name: "Beta" })
      .addEventListener("click", (e) => e.preventDefault());
    await u.click(within(row).getByRole("link", { name: "Beta" }));
    expect(open).toHaveBeenCalledTimes(1);
    row.focus();
    await u.keyboard("{Enter}");
    expect(open).toHaveBeenCalledTimes(2);
  });

  it("hides a column from the Columns menu, never the fixed one, and remembers the choice and the density", async () => {
    const u = userEvent.setup();
    const first = render(<DataTable rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" prefsKey="test" />);
    await u.click(screen.getByRole("button", { name: "Columns" }));
    const menu = screen.getByRole("group", { name: "Columns to show" });
    expect(within(menu).queryByLabelText("Case")).toBeNull();
    await u.click(within(menu).getByLabelText("Court"));
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Case", "Pages"]);
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("group", { name: "Columns to show" })).toBeNull();
    const compact = screen.getByRole("button", { name: "Compact rows" });
    await u.click(compact);
    expect(compact).toHaveAttribute("aria-pressed", "true");
    first.unmount();

    render(<DataTable rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" prefsKey="test" />);
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Case", "Pages"]);
    expect(screen.getByRole("button", { name: "Compact rows" })).toHaveAttribute("aria-pressed", "true");
  });

  it("a plain table has no toolbar and no paging", () => {
    render(<DataTable rows={many(40)} columns={COLUMNS} rowKey={(r) => r.id} caption="Synthetic cases" plain />);
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(names()).toHaveLength(40);
  });
});
