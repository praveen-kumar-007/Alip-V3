/**
 * LIVE: every screen of the app rendered (jsdom, not a real browser) against the real demo API, as each role.
 * Run with `npm run test:live` while backend/scripts/devserver.py serves port 8000.
 * What this cannot show: layout, colours, real focus rings, real image loading, real file downloads.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "../components/Toast";
import { act, configure, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import * as ep from "../api/endpoints";
import type { CaseDetail, Role } from "../api/types";
import { App } from "../App";
import { AuthProvider } from "../auth";
import { DEV_EMBEDDER_BANNER } from "../pages/Search";
import { PHYSICAL_NOTE } from "../pages/Seizures";
import { makeQueryClient } from "../queryClient";
import { DEMO, installLive, requestLog, serverIsUp, actAsNobody, actAs } from "./harness";

configure({ asyncUtilTimeout: 8000 });

let caseId = 0;
let demo: CaseDetail;
let bookId = 0;

/** Open the app at an address as a role. The session is restored through /auth/me, as after a page reload. */
async function open(role: Role | null, path: string) {
  if (role) await actAs(role);
  else actAsNobody();
  setCsrfToken(null);
  const view = render(
    <QueryClientProvider client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <ToastProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, user: userEvent.setup() };
}

const settled = () => waitFor(() => expect(screen.queryAllByRole("status").filter((s) => s.classList.contains("state-loading"))).toHaveLength(0));

beforeAll(async () => {
  installLive();
  if (!(await serverIsUp())) throw new Error("The demo API is not running on port 8000. Start backend/scripts/devserver.py first.");
  await actAs("reviewer");
  const found = (await ep.listCases()).find((c) => c.label.startsWith("SYNTHETIC DEMO CASE"));
  if (!found) throw new Error("The synthetic demo case is missing. Start devserver.py with --fresh.");
  caseId = found.id;
  demo = await ep.getCase(caseId);
  bookId = demo.books[0]!.id;
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:live-test", revokeObjectURL: () => undefined }));
});

describe("sign in", () => {
  it("with no session the app shows the sign-in page; a wrong password shows the server's reason; the right one opens the cases", async () => {
    const { user } = await open(null, `/cases/${caseId}/status`);
    await user.type(await screen.findByLabelText("User name"), DEMO.reader!.username);
    await user.type(screen.getByLabelText("Password"), "wrong-password-here");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), DEMO.reader!.password);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    // it returns to the address first asked for
    expect(await screen.findByRole("heading", { name: "Status board" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Your account: .+, reader$/ }));
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});

describe("as reviewer", () => {
  it("Cases: the list with files, pages, reports and open issues; New case is offered", async () => {
    await open("reviewer", "/cases");
    const link = await screen.findByRole("link", { name: demo.label });
    expect(link).toHaveAttribute("href", `/cases/${caseId}`);
    const row = link.closest("tr")!;
    expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(expect.arrayContaining([String(demo.books.reduce((n, b) => n + b.page_count, 0)), String(demo.reports.length)]));
    expect(screen.getByRole("columnheader", { name: "FIR number" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New case" })).toBeInTheDocument();
  });

  it("Case overview: checks (zero says “clean”), files with SHA-256, reports with boundaries and evidence, jobs with stages; Mark finished shows the database's refusal", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}`);
    expect(await screen.findByRole("heading", { name: "Case overview" })).toBeInTheDocument();
    expect(screen.getByText(demo.label, { selector: ".case-title" })).toBeInTheDocument();

    // Files: the table, and under it the details of the chosen file
    expect(within(await screen.findByRole("table", { name: "Files of this case" })).getAllByRole("rowheader")).toHaveLength(demo.books.length);
    const card = await screen.findByRole("article", { name: `File ${demo.books[0]!.file_name}` });
    const sha = demo.books[0]!.sha256;
    expect(within(card).getByText(`${sha.slice(0, 8)}…${sha.slice(-6)}`)).toHaveAttribute("title", sha);
    expect(within(card).getByRole("button", { name: /Copy the full SHA-256/ })).toBeInTheDocument();
    await within(card).findByText("Pages covered by a span");
    await user.click(within(card).getByRole("button", { name: "Verify file" }));
    expect(await within(card).findByText("✓ unchanged")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "Mark finished" }));
    const alert = await within(card).findByRole("alert");
    expect(alert).toHaveTextContent("Rule: book_finish_gate");
    console.log(`[live-ui] Mark finished refusal shown: ${alert.textContent}`);

    await user.click(screen.getByRole("tab", { name: /^Checks/ }));
    const checks = await screen.findByRole("table", { name: "Checks of this case" });
    expect(within(checks).getAllByRole("row")).toHaveLength(16);
    const cleanRow = within(checks).getByText("Pages that no span covers").closest("tr")!;
    expect(cleanRow).toHaveTextContent("clean");
    const dirty = within(checks).getByText("Pages with no span confirmed by a person").closest("tr")!;
    expect(dirty).not.toHaveTextContent("clean");
    expect(within(dirty).getAllByRole("cell")[0]!.textContent).toMatch(/^\d+ rows$/);

    await user.click(screen.getByRole("tab", { name: /^Reports and boundaries/ }));
    const report = await screen.findByRole("article", { name: `Report ${demo.reports[0]!.label}` });
    expect(within(report).getAllByText(demo.reports[0]!.extents[0]!.start_evidence_text!).length).toBeGreaterThan(0);
    expect(within(report).getByRole("button", { name: /Confirm/ })).toBeInTheDocument();
    expect(within(report).getByRole("button", { name: "Reject" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add report by hand" })).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Jobs" }));
    const jobs = await screen.findByRole("table", { name: "Jobs of this case" });
    const jobRows = within(jobs).getAllByRole("row").slice(1);
    await user.click(within(jobRows[jobRows.length - 1]!).getAllByRole("cell")[0]!);
    const drawer = await screen.findByRole("dialog", { name: /^Job \d+/ });
    expect(await within(drawer).findByText("ingest finished")).toBeInTheDocument();
    expect(within(drawer).getByRole("columnheader", { name: "Seconds" })).toBeInTheDocument();
  });

  it("Upload: two buttons; a supplementary upload refuses to start without the report and the date, and sends nothing", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/upload`);
    expect(await screen.findByRole("button", { name: "Upload charge sheet" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Upload additional documents handed over by the police (M33)" }));
    expect(within(screen.getByLabelText("For which report (required)")).getByRole("option", { name: demo.reports[0]!.label })).toBeInTheDocument();
    const before = requestLog.filter((r) => r.method === "POST").length;
    await user.upload(screen.getByLabelText("PDF file"), new File(["%PDF-1.4 synthetic"], "x.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: "Start upload" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Choose the report these documents are for.");
    expect(alert).toHaveTextContent("Give the date the documents were received.");
    expect(requestLog.filter((r) => r.method === "POST").length).toBe(before);
  });

  it("Page viewer: FILE and PRINTED page labelled apart, the image, span chips, two readings in columns, the digit disagreement in words with its box", async () => {
    const { container } = await open("reviewer", `/cases/${caseId}/books/${bookId}/pages/9`);
    const file = (await screen.findByText("FILE page")).closest("div")!;
    expect(file).toHaveTextContent("9 of 12");
    expect(screen.getByText("PRINTED page").closest("div")).toHaveTextContent("11");
    expect(screen.getByText("Offset (printed minus file)").closest("div")).toHaveTextContent("-2");
    const img = screen.getByRole("img", { name: "Scan of file page 9" });
    expect(img.getAttribute("src")).toMatch(/^\/api\/v1\/pages\/\d+\/image$/);
    const list = screen.getByRole("navigation", { name: "Pages of this file" });
    expect(within(list).getAllByRole("link")).toHaveLength(12);
    expect(within(list).getByRole("link", { current: "page" })).toHaveTextContent("file p. 9");
    expect(within(list).getByRole("link", { current: "page" })).toHaveTextContent("M33");
    const dis = await screen.findByRole("region", { name: "Where the readings disagree" });
    expect(await within(dis).findByText("number")).toHaveClass("badge-bad");
    expect(within(dis).getAllByText("984100").length).toBeGreaterThan(0); // twice once a reading has been chosen
    expect(within(dis).getAllByText("984106").length).toBeGreaterThan(0);
    expect(within(dis).getByRole("button", { name: "Reading 1 is right" })).toBeInTheDocument();
    expect(within(dis).getByLabelText("or type what the page shows")).toBeInTheDocument();
    expect(container.querySelectorAll(".overlay-box.overlay-digit")).toHaveLength(1);
    const readings = screen.getByRole("region", { name: "Readings of this page, side by side" });
    expect(await within(readings).findByRole("heading", { name: "Reading: paddle" })).toBeInTheDocument();
    expect(within(readings).getByRole("heading", { name: "Reading: pdftext" })).toBeInTheDocument();
    expect(within(readings).getByText(/dev stand-in \(NOT an OCR engine\).*average confidence: 91.00%/)).toBeInTheDocument();
    expect(within(readings).getAllByText(/98410[06]/).filter((e) => e.tagName === "MARK")).toHaveLength(2);
    expect(screen.getByLabelText(/Correct the PRINTED page number/)).toHaveValue("11");
    expect(await within(screen.getByRole("region", { name: "Spans covering this page" })).findByText(/M33/)).toBeInTheDocument();
  });

  it("Spans: the list with rule, evidence and score; confirm from the screen and take it back with a reason; shortcuts help; X99 queue", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/books/${bookId}/spans`);
    await screen.findByRole("heading", { name: "Spans" });
    const table = await screen.findByRole("table", { name: /Spans of/ });
    expect(within(table).getByText("FORWARDING REPORT")).toBeInTheDocument();
    expect(within(table).getByText("cue:forwarding report")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Show"), "unconfirmed");
    const rows = () => within(screen.getByRole("table", { name: /Spans of/ })).getAllByRole("row").slice(1);
    const count = rows().length;
    expect(count).toBeGreaterThan(0);
    const code = within(rows()[0]!).getByRole("rowheader").textContent!;
    await user.click(within(rows()[0]!).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(rows()).toHaveLength(count - 1));
    console.log(`[live-ui] span “${code}” confirmed from the Spans screen; unconfirmed spans ${count} -> ${count - 1}`);

    await user.selectOptions(screen.getByLabelText("Show"), "all");
    const row = within(screen.getByRole("table", { name: /Spans of/ })).getByRole("rowheader", { name: code }).closest("tr")!;
    expect(within(row).getByText("reviewer")).toHaveClass("badge-ok");
    await user.click(within(row).getByRole("button", { name: "Unconfirm" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Reason/), "live test: restoring the demo state");
    await user.click(within(dialog).getByRole("button", { name: "Unconfirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.selectOptions(screen.getByLabelText("Show"), "unconfirmed");
    await waitFor(() => expect(rows()).toHaveLength(count));

    act(() => (document.activeElement as HTMLElement | null)?.blur()); // shortcuts are off while a form control has the focus
    await user.keyboard("?");
    const help = await screen.findByRole("dialog", { name: "Keyboard shortcuts on the Spans screen" });
    expect(help).toHaveTextContent("Confirm the selected span");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    await user.keyboard("n");
    const form = await screen.findByRole("dialog", { name: /New span in/ });
    const codeSelect = within(form).getByLabelText("Code");
    expect(within(codeSelect).getAllByRole("group").map((g) => g.getAttribute("label"))).toEqual(["M: parts of the report", "X: other papers"]);
    expect(within(codeSelect).getAllByRole("option")).toHaveLength(55);
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("tab", { name: /^Unclassified pages \(X99 queue\)/ }));
    expect(await screen.findByText(/No page of this file has X99 as its only code/)).toBeInTheDocument();
  });

  it("Status board: 33 rows, undecided cells say “to decide”, and MISFILED without the other report shows the database's reason and rule", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/status`);
    const grid = await screen.findByRole("grid");
    expect(within(grid).getAllByRole("rowheader")).toHaveLength(33);
    const cells = within(grid).getAllByRole("gridcell");
    const undecided = cells.filter((c) => /: to decide$/.test(c.getAttribute("aria-label") ?? ""));
    expect(undecided.length).toBeGreaterThan(0);
    expect(within(grid).queryByText("MISSING")).toBeNull();
    expect(screen.getByText("Cells expected").closest("div")).toHaveTextContent("33");
    const coverage = screen.getByRole("region", { name: "Coverage of each file" });
    expect(await within(coverage).findByRole("rowheader", { name: demo.books[0]!.file_name })).toBeInTheDocument();
    expect(within(coverage).getByRole("columnheader", { name: "Balanced" })).toBeInTheDocument();

    const target = undecided[0]!;
    act(() => cells[0]!.focus());
    await user.keyboard("{ArrowDown}");
    expect(cells[1] ?? cells[0]).toHaveFocus();
    act(() => target.focus());
    await user.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("nobody has decided this cell");
    expect(await within(dialog).findAllByRole("radio")).toHaveLength(9);
    await user.click(within(dialog).getByRole("radio", { name: /MISFILED/ }));
    expect(dialog).toHaveTextContent("MISFILED must name the other report");
    await user.click(within(dialog).getByRole("button", { name: "Save status" }));
    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent("Rule: segment_status_check");
    expect(alert).toHaveTextContent(/segment_status/);
    console.log(`[live-ui] status refusal shown for ${target.getAttribute("aria-label")}: ${alert.textContent}`);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(target.getAttribute("aria-label")).toMatch(/: to decide$/);
  });

  it("Issues: grouped by file and page with the page image; a digit disagreement shows both readings and is decided inline", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/issues?kind=ocr_digit_disagreement&view=pages`);
    await screen.findByRole("heading", { name: "Issues" });
    await settled();
    const groups = screen.queryAllByRole("region", { name: /file page/ });
    if (groups.length === 0) {
      // every digit disagreement of the demo case was already decided by an earlier run (devserver.py --fresh brings them back)
      console.log("[live-ui] no open digit disagreement left; checking the resolved ones instead");
      await user.selectOptions(screen.getByLabelText("Status"), "resolved");
      const resolved = await screen.findAllByRole("region", { name: /file page/ });
      expect(await within(resolved[0]!).findByText("chosen")).toBeInTheDocument();
      return;
    }
    const group = groups[0]!;
    expect(within(group).getByRole("img").getAttribute("src")).toMatch(/^\/api\/v1\/pages\/\d+\/image$/);
    expect(within(group).getByRole("link", { name: /^file p\. \d+$/ })).toBeInTheDocument();
    expect(await within(group).findByText("number")).toBeInTheDocument();
    expect(within(group).getAllByText("984106").length).toBeGreaterThan(0);
    expect(within(group).getAllByRole("button", { name: "Resolve" }).length).toBeGreaterThan(0);
    expect(within(screen.getByLabelText("Kind (with the number open)")).getAllByRole("option").length).toBeGreaterThan(2);
    const label = group.getAttribute("aria-label");
    await user.click(within(group).getByRole("button", { name: "Reading 1 is right" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: label! })).toBeNull()); // it left the open queue
    console.log(`[live-ui] reading chosen inline on the Issues screen for ${label}`);
    await user.selectOptions(screen.getByLabelText("Status"), "resolved");
    const done = await screen.findByRole("region", { name: label! });
    expect(await within(done).findByText("chosen")).toBeInTheDocument();
    expect(done).toHaveTextContent("reading chosen: 984100");
    expect(within(done).getByRole("button", { name: "Reopen" })).toBeInTheDocument();
  });

  it("Parts: 22 tables with counts; a table shows every field, the page link, the exact words; the add form is built from the fields", async () => {
    const first = await open("reviewer", `/cases/${caseId}/parts`);
    const link = await screen.findByRole("link", { name: "8-9 Accused (sent up / not sent up)" });
    expect(screen.getAllByRole("row")).toHaveLength(23);
    expect(link).toHaveAttribute("href", `/cases/${caseId}/parts/charge_sheet_accused`);
    first.unmount();

    const { user } = await open("reviewer", `/cases/${caseId}/parts/charge_sheet_accused`);
    expect(await screen.findByText("1. Alpha Synthetic, aged 40, Share Broker")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "file p. 3" })[0]).toHaveAttribute("href", `/cases/${caseId}/books/${bookId}/pages/3`);
    for (const col of ["Source page", "As written on the page", "Name", "No. in sheet", "Read by", "Confirmed by"]) expect(await screen.findByRole("columnheader", { name: col })).toBeInTheDocument();
    expect(screen.getAllByText("Rule")[0]).toHaveAttribute("title", "Written by the exact rule “accused_sent_up”");
    expect(screen.getByLabelText(/^Show the \d+ columns? with no value$/)).not.toBeChecked();
    await user.click(screen.getAllByRole("button", { name: "Correct" })[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Span the value is read from (required)")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("FILE page (required)")).toHaveValue(3);
    expect(within(dialog).getByLabelText("The exact words on the page (required)")).toHaveValue("");
    expect(within(dialog).getByLabelText("Name (required)")).toHaveValue("Alpha Synthetic");
    expect(within(dialog).getByLabelText("Occupation")).toHaveValue("");
    expect(within(dialog).getByRole("button", { name: "Save correction" })).toBeDisabled();
    await user.keyboard("{Escape}");
  });

  it("Header sources: each header field with its words and page", async () => {
    await open("reviewer", `/cases/${caseId}/parts/header-sources`);
    expect(await screen.findByText("District: Sampleshire")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /\(synthetic-bundle\.pdf, p\. \d+\)/ }).length).toBeGreaterThan(0);
  });

  it("Seizure list: items as written, kind, original/xerox with “unknown” shown plainly, identifiers, page links, the note on physical objects", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/seizures`);
    const items = await screen.findByRole("table", { name: "Seized items, as written in the seizure memos" });
    expect(screen.getByText(new RegExp(PHYSICAL_NOTE.replace(/[.;]/g, "\\$&")))).toBeInTheDocument();
    const row = within(items).getByText("Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002").closest("tr")!;
    expect(within(row).getAllByRole("cell")[0]).toHaveTextContent("PN-1");
    expect(within(row).getByText("unknown")).toBeInTheDocument();
    expect(row).toHaveTextContent("no deciding words recorded");
    expect(row).toHaveTextContent("cheque: 984100");
    expect(within(row).getByRole("link", { name: "file p. 7" })).toHaveAttribute("href", `/cases/${caseId}/books/${bookId}/pages/7`);
    await user.click(screen.getByRole("tab", { name: /^Seizure memos/ }));
    expect(within(await screen.findByRole("table", { name: "Seizure memos read from the charge sheet" })).getByRole("rowheader", { name: "PN-1" })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /^What the police supplied/ }));
    const supplied = await screen.findByRole("table", { name: "Documents the police supplied" });
    const xerox = within(supplied).getByText("11 Xerox copy of Cheque No. 984100 Sample Bank, Sampletown Branch").closest("tr")!;
    expect(within(xerox).getByText("xerox")).toBeInTheDocument();
    expect(xerox).toHaveTextContent("decided by the words");
  });

  it("Register: position and where found in the server's words, references with page and original/xerox, the both-places note, the retally queue, and the two exports", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/register`);
    await screen.findByRole("heading", { name: "Tally / supply register" });
    expect(screen.getByText(/is counted once\. Both references are shown\. It is not an error\./)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Seized items and whether each was supplied" });
    const line = within(table).getByRole("rowheader", { name: /^Cheque No\. 984100/ }).closest("tr")!;
    expect(within(line).getByText("SUPPLIED")).toHaveClass("badge-ok");
    expect(within(line).getByText(/^IN (CHARGE SHEET BUNDLE|BOTH PLACES)$/)).toBeInTheDocument();
    expect(within(line).getAllByRole("link", { name: "file p. 9" })[0]).toHaveAttribute("href", `/cases/${caseId}/books/${bookId}/pages/9`);
    console.log(
      `[live-ui] register rows: ${within(table).getAllByRole("row").slice(1).map((r) => `item ${within(r).getAllByRole("cell")[1]!.textContent} = ${Array.from(r.querySelectorAll(".badge")).slice(1).map((b) => b.textContent).join(" / ")}`).join("; ")}`,
    );
    // a click on the row opens the full comparison of that item
    await user.click(within(line).getByText("SUPPLIED"));
    const item = await screen.findByRole("article", { name: "Memo PN-1, item 1" });
    expect(within(item).getAllByText("xerox").length).toBeGreaterThan(0);
    expect(item).toHaveTextContent("same identifier on both sides: cheque 984100");
    expect(within(item).getByRole("button", { name: "Mark partly supplied" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText(/DUPLICATE/)).toBeNull();
    await user.click(screen.getByRole("tab", { name: /^Summary by memo/ }));
    expect(within(await screen.findByRole("table", { name: "Summary of the tally by seizure memo" })).getByRole("rowheader", { name: "PN-1" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /^Supplied but not listed/ })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /^Waiting to be tallied again/ }));
    expect(screen.getByRole("button", { name: "Run tally again" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Word/ }));
    expect(await screen.findByText(new RegExp(`not-supplied-case-${caseId}\\.docx \\(\\d+ bytes\\) was downloaded`))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /PDF/ }));
    expect(await screen.findByText(new RegExp(`not-supplied-case-${caseId}\\.pdf \\(\\d+ bytes\\) was downloaded`))).toBeInTheDocument();
  });

  it("Conflicts: the severity rules from the server and plain empty states (the demo case has no conflict)", async () => {
    await open("reviewer", `/cases/${caseId}/conflicts`);
    expect(await screen.findByText("exactly one original and the rest xerox")).toBeInTheDocument();
    expect(screen.getByText("the original/xerox mark of an article is not known")).toBeInTheDocument();
    expect(screen.getByText("No undecided conflict among the seized articles.")).toBeInTheDocument();
    expect(screen.getByText("No undecided conflict among the supplied articles.")).toBeInTheDocument();
  });

  it("Search: the development-embedder banner, hits with citation links, segment code and why each was returned", async () => {
    const { user } = await open("reviewer", `/cases/${caseId}/search`);
    await user.type(await screen.findByLabelText("Search for"), "cheque 984100");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText(DEV_EMBEDDER_BANNER)).toBeInTheDocument();
    const hits = within(await screen.findByRole("list", { name: "Search results" })).getAllByRole("listitem");
    expect(hits.length).toBeGreaterThan(0);
    for (const hit of hits) {
      const cite = within(hit).getByRole("link", { name: /^\(.+, p\. \d+\)$/ });
      expect(cite.getAttribute("href")).toMatch(new RegExp(`^/cases/${caseId}/books/\\d+/pages/\\d+$`));
      expect(hit).toHaveTextContent("Why it was returned:");
      expect(hit.textContent).toMatch(/(exact match of|keyword match: rank \d+, score [\d.]+|similarity of the text: rank \d+, score [\d.-]+)/);
      if (/similarity of the text/.test(hit.textContent ?? "")) expect(hit.textContent).toMatch(/similarity of the text: rank \d+, score -?[\d.]+/);
    }
    expect(hits[0]).toHaveTextContent("exact match of “984100”");
    await user.click(screen.getByRole("radio", { name: "Exact words only" }));
    await waitFor(() => expect(screen.getByText(/mode: exact/)).toBeInTheDocument());
    expect(within(screen.getByLabelText("Segment code")).getAllByRole("option")).toHaveLength(55);
  });

  it("Law: every unverified row carries [verify]; a reviewer gets no Mark verified button; the server's note is shown", async () => {
    await open("reviewer", "/law");
    const law = await ep.lawSections();
    await screen.findByRole("heading", { name: "Law table" });
    const unverified = law.sections.filter((s) => !s.verified).length;
    expect(await screen.findByText(`${unverified} still marked [verify]`)).toBeInTheDocument();
    // the table shows 25 rows a page: every unverified row on this page carries the mark
    const table = screen.getByRole("table", { name: "Sections and the corresponding section of the new codes" });
    const shown = within(table).getAllByRole("row").slice(1);
    expect(shown.filter((r) => within(r).queryByText("[verify]")).length).toBe(law.sections.slice(0, shown.length).filter((s) => !s.verified).length);
    expect(screen.getByText(law.note)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark verified" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Users" })).toBeNull();
  });

  it("Administration is closed to a reviewer", async () => {
    await open("reviewer", "/admin");
    expect(await screen.findByRole("heading", { name: "This screen needs the administrator role" })).toBeInTheDocument();
  });
});

describe("as reader", () => {
  it("sees the screens but no write controls", async () => {
    const first = await open("reader", `/cases/${caseId}`);
    const card = await screen.findByRole("article", { name: `File ${demo.books[0]!.file_name}` });
    await settled();
    for (const name of ["Continue processing", "Mark finished", "Verify file"]) expect(within(card).queryByRole("button", { name })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add report by hand" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Confirm/ })).toBeNull();
    first.unmount();

    const spans = await open("reader", `/cases/${caseId}/books/${bookId}/spans`);
    await screen.findByRole("table", { name: /Spans of/ });
    for (const name of ["Confirm", "Reject", "Edit", "Unconfirm", "New span"]) expect(screen.queryByRole("button", { name })).toBeNull();
    spans.unmount();

    const upload = await open("reader", `/cases/${caseId}/upload`);
    expect(await screen.findByText(/Uploading needs the reviewer role/)).toBeInTheDocument();
    upload.unmount();

    const issues = await open("reader", `/cases/${caseId}/issues?view=pages`);
    await screen.findAllByRole("article");
    await settled();
    for (const name of ["Resolve", "Reject", "Reading 1 is right"]) expect(screen.queryByRole("button", { name })).toBeNull();
    issues.unmount();

    const register = await open("reader", `/cases/${caseId}/register`);
    await register.user.click(within((await screen.findByRole("rowheader", { name: /^Cheque No\. 984100/ })).closest("tr")!).getByText("SUPPLIED"));
    await screen.findByRole("article", { name: "Memo PN-1, item 1" });
    for (const name of ["Mark partly supplied", "Confirm match"]) expect(screen.queryByRole("button", { name })).toBeNull();
    await register.user.keyboard("{Escape}");
    await register.user.click(screen.getByRole("tab", { name: /^Waiting to be tallied again/ }));
    expect(screen.queryByRole("button", { name: "Run tally again" })).toBeNull();
    expect(screen.getByRole("button", { name: /Word/ })).toBeInTheDocument(); // a reader may export
    register.unmount();

    const { user } = await open("reader", `/cases/${caseId}/status`);
    const cell = (await screen.findAllByRole("gridcell"))[0]!;
    await user.click(cell);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Your sign-in can read the board but not change it.");
    expect(within(dialog).queryByRole("button", { name: "Save status" })).toBeNull();
  });
});

describe("as administrator", () => {
  it("Administration: users, case members, the audit log with before/after, and Verify chain", async () => {
    const { user } = await open("administrator", "/admin");
    expect(await screen.findByRole("rowheader", { name: /^reviewer/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New user" })).toBeInTheDocument();
    expect(screen.getByLabelText("Role of reader")).toHaveValue("reader");
    expect(screen.getAllByRole("button", { name: "Reset password" }).length).toBeGreaterThanOrEqual(3);
    expect(screen.getAllByRole("button", { name: "Deactivate" }).length).toBeGreaterThanOrEqual(3);

    await user.click(screen.getByRole("tab", { name: "Case members" }));
    await user.selectOptions(await screen.findByLabelText("Case"), String(caseId));
    expect(await screen.findByRole("rowheader", { name: /^reader/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Add a user to this case")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Audit log" }));
    await user.type(await screen.findByLabelText("Action begins with"), "status.set");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(screen.getAllByRole("rowheader").every((h) => h.textContent === "status.set")).toBe(true));
    await user.click(screen.getAllByRole("button", { name: "Show" })[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Before" })).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "After" })).toBeInTheDocument();
    expect(dialog).toHaveTextContent('"status":');
    await user.keyboard("{Escape}");
    await user.clear(screen.getByLabelText("Action begins with"));
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    const older = await screen.findByRole("button", { name: /^Older/ });
    await waitFor(() => expect(older).toBeEnabled());
    const firstId = screen.getAllByRole("row")[1]!.querySelector("td")!.textContent;
    await user.click(older);
    await waitFor(() => expect(screen.getByText("Page 2")).toBeInTheDocument());
    await waitFor(() => expect(Number(screen.getAllByRole("row")[1]!.querySelector("td")!.textContent)).toBeLessThan(Number(firstId)));
    // the screen must show the verdict the server gives, whichever it is
    const verdict = await ep.auditVerify();
    await user.click(screen.getByRole("button", { name: "Verify chain" }));
    expect(await screen.findByText(verdict.intact ? "✓ chain intact" : "CHAIN BROKEN")).toBeInTheDocument();
    console.log(`[live-ui] audit chain as the server reports it: intact=${verdict.intact}, rows=${verdict.rows}, broken=${JSON.stringify(verdict.broken)}`);
  });

  it("Law: an administrator gets Mark verified on unverified rows, and it asks before recording", async () => {
    const { user } = await open("administrator", "/law");
    const buttons = await screen.findAllByRole("button", { name: "Mark verified" });
    expect(buttons.length).toBeGreaterThan(0);
    await user.click(buttons[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("a lawyer has checked this row against the bare Act");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" })); // nothing is recorded by this test
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("Case overview: an administrator sees every case and the write controls", async () => {
    await open("administrator", `/cases/${caseId}`);
    const card = await screen.findByRole("article", { name: `File ${demo.books[0]!.file_name}` });
    expect(within(card).getByRole("button", { name: "Continue processing" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Users" })).toHaveAttribute("href", "/admin?tab=users");
    expect(screen.getByRole("button", { name: "Delete case" })).toBeInTheDocument();
  });
});
