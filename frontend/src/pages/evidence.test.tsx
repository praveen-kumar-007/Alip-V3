/**
 * The two evidence situations the synthetic demo case does not contain (a PROBABLE tally line, an item found
 * in both places, an identifier conflict), rendered from stubbed API answers. All data here is SYNTHETIC.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";

describe("evidence screens", () => {
  beforeEach(() => setCsrfToken(null));
  afterEach(() => vi.unstubAllGlobals());

  it("seizure register: every article has an Open button for the memo page and one for the paper, with file and page; the other way round too", async () => {
    const memo = {
      seizure_id: 1, memo_no: "PN-1", memo_type: "Seizure Memo", memo_date: "2002-09-13", place: "Sample Town", seized_from_as_written: "A B (synthetic)", book_id: 1,
      file_name: "synthetic-bundle.pdf", start_page: 7, end_page: 8, evidence_text: "Seizure Memo No. PN-1", listed: 2, in_charge_sheet: 0, supplied_later: 0, partly: 0, probable: 1, not_supplied: 1,
      items: [
        { seizure_id: 1, seized_item_id: 3, item_no: "1", written_in_list: "Board resolution No. 4 (synthetic)", listed_book_id: 1, listed_page: 7, listed_file: "synthetic-bundle.pdf", kind_name: "Resolution",
          listed_copy_kind: "unknown", supply_position: "PROBABLE", where_found: "IN CHARGE SHEET BUNDLE", position: "likely match, to be confirmed", tally_id: 9, tally_status: "PROBABLE", matched_on: "similar text",
          confirmed_by: null, refs: [{ handover_item_id: 5, place: "bundle", book_id: 1, page_start: 11, page_end: 12, pages: "file pp. 11-12", copy_kind: "unknown", received_on: null, description: "Board Resolution",
            pass_no: 4, similarity: 0.81, matched_on: "similar text", result: "PROBABLE", file_name: "synthetic-bundle.pdf" }] },
        { seizure_id: 1, seized_item_id: 4, item_no: "2", written_in_list: "One CD marked ALIP-A (synthetic)", listed_book_id: 1, listed_page: 8, listed_file: "synthetic-bundle.pdf", kind_name: "Physical object",
          listed_copy_kind: "unknown", supply_position: "NOT SUPPLIED", where_found: "NOT FOUND YET", position: "NOT SUPPLIED", tally_id: 10, tally_status: "NOT_SUPPLIED", matched_on: null, confirmed_by: null, refs: [] },
      ],
    };
    stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-2" },
      "GET /cases/1": CASE,
      "GET /cases/1/reconciliation": { memos: [memo], totals: { listed: 2, in_charge_sheet: 0, supplied_later: 0, partly: 0, probable: 1, not_supplied: 1 }, handovers: [], documents_in_charge_sheet: 1, m33: [], note: "n" },
      "GET /cases/1/documents-vs-seizure": {
        documents: [{ id: 5, description: "Board Resolution (synthetic)", kind_name: "Resolution", copy_kind: "unknown", book_id: 1, file_name: "synthetic-bundle.pdf", page_start: 11, page_end: 12, part_code: "M28",
          handed_over_later: false, received_on: null, position: "likely listed, to be confirmed",
          listed_in: [{ seized_item_id: 3, tally_id: 9, memo_no: "PN-1", memo_type: "Seizure Memo", item_no: "1", written: "Board resolution No. 4 (synthetic)", memo_book_id: 1, memo_page: 7,
            memo_file: "synthetic-bundle.pdf", result: "PROBABLE", matched_on: "similar text", similarity: 0.81, confirmed_by: null }] }],
        totals: { papers: 1, in_a_seizure_memo: 0, likely: 1, in_no_seizure_memo: 0 }, note: "n",
      },
      "POST /tally/9/confirm": { id: 9, status: "MATCHED" },
    });
    const u = userEvent.setup();
    // The memo-by-memo "Seizure register" was removed on 2 December 2026 (the Tally and the Seizure list show the same
    // memos and articles). What stays here is the reading the other way round, and the police handovers.
    renderApp("/cases/1/reconciliation");
    expect(await screen.findByRole("heading", { name: "Papers and police handovers" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /Memo by memo/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Seizure register" })).toBeNull();               // no such tab among the case screens any more
    expect(document.body.textContent).not.toMatch(/M33[A-M]/);
    expect(u).toBeDefined();
    const papers = await screen.findByRole("table", { name: "Papers in the files and the seizure memo that lists each" });
    const paper = within(papers).getByRole("rowheader", { name: /Board Resolution \(synthetic\)/ }).closest("tr") as HTMLElement;
    expect(within(paper).getByRole("link", { name: "Open the paper, pages 11–12" })).toHaveAttribute("href", "/cases/1/books/1/pages/11");
    expect(within(paper).getByRole("link", { name: "Open memo page, page 7" })).toHaveAttribute("href", "/cases/1/books/1/pages/7");
    expect(paper).toHaveTextContent("Seizure Memo PN-1, article 1");
    expect(paper).toHaveTextContent("part M28");
  });

  it("tally: positions in plain words that filter; a likely match is checked side by side with Confirm / Reject; both places is counted once", async () => {
    const base = {
      case_id: 1, seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", by_other_agency: null, item_kind: "resolution", listed_copy_kind: "unknown", quantity: null, amount: null,
      pages_stated: null, listed_book_id: 1, listed_page: 7, is_not_specified: false, missing_pages: null, confirmed_by: null, listed_file: "synthetic-bundle.pdf",
    };
    const ref = { received_on: null, pass_no: 1, similarity: null, matched_on: "same identifier", result: "MATCHED" };
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-2" },
      "GET /cases/1": CASE,
      "GET /cases/1/register": {
        items: [
          {
            ...base, seized_item_id: 3, item_no: "3", written_in_list: "Board resolution No. 4 dated 03/07/2002", tally_id: 9, tally_status: "PROBABLE", pass_no: 4, similarity: "0.8123",
            matched_on: "similar text", seized_text: "Board resolution No. 4 dated 03/07/2002", supplied_text: "Board Resolution No. 4 Resolved at the meeting", supply_position: "PROBABLE",
            where_found: "IN SUPPLEMENTARY",
            refs: [{ handover_item_id: 5, place: "supplementary", book_id: 2, page_start: 2, page_end: 2, pages: "file p. 2", copy_kind: "unknown", received_on: "2003-05-02",
              description: "Board Resolution No. 4", pass_no: 4, similarity: 0.8123, matched_on: "similar text", result: "PROBABLE" }],
          },
          {
            ...base, seized_item_id: 1, item_no: "1", written_in_list: "Cheque No. 984100", tally_id: 1, tally_status: "MATCHED", pass_no: 1, similarity: null, matched_on: "same identifier",
            seized_text: null, supplied_text: null, supply_position: "SUPPLIED", where_found: "IN BOTH PLACES",
            refs: [
              { ...ref, handover_item_id: 1, place: "bundle", book_id: 1, page_start: 9, page_end: 9, pages: "file p. 9", copy_kind: "xerox", description: "Xerox copy of Cheque" },
              { ...ref, handover_item_id: 4, place: "supplementary", book_id: 2, page_start: 1, page_end: 1, pages: "file p. 1", copy_kind: "original", description: "Original Cheque" },
            ],
          },
        ],
        summary: [], supplied_not_listed: [], retally_queue: [], note: "A thing found in both places is not an error: both references are shown and it is counted once.",
      },
      "POST /tally/9/confirm": { id: 9, status: "MATCHED" },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/register");
    // the positions are boxes that also filter, in plain words
    const cards = await screen.findByRole("group", { name: "Show articles by position" });
    expect(within(cards).getByRole("button", { name: /To confirm\s*1/ })).toBeInTheDocument();
    expect(within(cards).getByRole("button", { name: /Found\s*1/ })).toBeInTheDocument();
    expect(screen.getByText(/1 likely match waits for your decision/)).toBeInTheDocument();

    // "Start checking" opens the likely match beside its memo, with both texts and Confirm / Reject
    await u.click(screen.getByRole("button", { name: "Start checking" }));
    const probable = await screen.findByRole("article", { name: "Memo PN-1, item 3" });
    expect(probable).toHaveTextContent("81% alike");
    expect(probable).toHaveTextContent("It does not count as supplied until a person confirms it.");
    expect(within(probable).getByRole("heading", { name: "Seized: text in the list" })).toBeInTheDocument();
    expect(within(probable).getByRole("heading", { name: "Supplied: text of the proposed match" })).toBeInTheDocument();
    expect(within(probable).getByText("Resolved")).toHaveClass("diff-mark");
    expect(within(probable).getByRole("button", { name: "Reject: not the same thing" })).toBeInTheDocument();
    await u.click(within(probable).getByRole("button", { name: /Confirm: it is the same thing/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/tally/9/confirm"))).toBe(true));
    const post = calls.find((c) => c.method === "POST");
    expect(post?.headers["X-CSRF-Token"]).toBe("csrf-2");
    expect(post?.body).toEqual({ handover_item_id: null });
    await u.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    // the list: every article with its position; both places is counted once; a click opens the comparison
    await u.click(within(cards).getByRole("button", { name: /All articles/ }));
    const list = screen.getByRole("list", { name: "Seized articles" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    await u.click(within(list).getByRole("button", { name: "Open memo PN-1, item 1: Found" }));
    const both = await screen.findByRole("article", { name: "Memo PN-1, item 1" });
    expect(both).toHaveTextContent("found in both places");
    expect(both).toHaveTextContent("Found in both places: counted once, not an error.");
    expect(within(both).getByRole("link", { name: "file p. 9" })).toHaveAttribute("href", "/cases/1/books/1/pages/9");
    expect(within(both).getByRole("link", { name: "file p. 1" })).toHaveAttribute("href", "/cases/1/books/2/pages/1");
    expect(within(both).getAllByText("original").length).toBeGreaterThan(0);
    expect(within(both).getAllByText("xerox").length).toBeGreaterThan(0);
    expect(screen.queryByText(/duplicate/i)).toBeNull();
    await u.keyboard("{Escape}");

    // the table view keeps every column for those who want it
    await u.click(screen.getByRole("button", { name: "Table" }));
    const table = screen.getByRole("table", { name: "Seized articles and whether each was found" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      expect.arrayContaining(["Position", "Written in the seizure list", "Where found", "Paper at", "Alike"]),
    );
    const line = within(table).getByRole("rowheader", { name: "Cheque No. 984100" }).closest("tr") as HTMLElement;
    expect(within(line).getByText("Found")).toHaveClass("badge-ok");
  });

  it("check by the office's rules: one button for the whole case, one per memo; the result with its near miss; the report of rule R9", async () => {
    const item = {
      case_id: 1, seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", by_other_agency: null, item_kind: "cheque", listed_copy_kind: "unknown", quantity: null, amount: null,
      pages_stated: null, listed_book_id: 1, listed_page: 7, is_not_specified: false, missing_pages: null, confirmed_by: null, listed_file: "synthetic-bundle.pdf",
      seized_item_id: 1, item_no: "1", written_in_list: "Cheque No. 984100 dated 19/03/2002 (synthetic)", tally_id: 1, tally_status: "NOT_SUPPLIED", pass_no: null, similarity: null,
      matched_on: null, seized_text: null, supplied_text: null, supply_position: "NOT SUPPLIED", where_found: "NOT FOUND YET", refs: [],
    };
    const check = {
      seized_item_id: 1, seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", memo_date_as_written: "13/09/2002", item_no: "1", item_kind: "cheque",
      description: item.written_in_list, amount_as_written: null, item_date_as_written: "19/03/2002", listed_book_id: 1, listed_page: 7, listed_file: "synthetic-bundle.pdf",
      tally_status: "NOT_SUPPLIED", position: "NOT_FOUND", found_by: null, mark: null, check_id: 4, run_id: 2, check_status: "NOT_FOUND", documents: [], mentions: [],
      near_misses: [{ book_id: 2, page: 1, file_name: "synthetic-later.pdf", place: "supplementary", quote: "Original Cheque No. 984100", date_as_written: "19/02/2002",
        reason: "the document is dated 19/02/2002; the memo gives 2002-03-19" }],
      matched_on: null, undated: false, memo_date_not_stated: false, ocr_uncertain: false, reason: "The only cheque of that number carries another date.",
      checked_at: "2026-12-07T10:00:00Z", model: "claude-opus-5-5", pages_read: 12, scans_opened: ["book 2 p. 1"], looked_for: {},
      times_checked: 2, history: [{ run_id: 1, status: "NEEDS_PERSON", at: "2026-12-06T10:00:00Z" }, { run_id: 2, status: "NOT_FOUND", at: "2026-12-07T10:00:00Z" }],
    };
    const mentioned = { ...item, seized_item_id: 3, item_no: "3", written_in_list: "Account statement of Alpha Synthetic, account 2463 (synthetic)", tally_id: 3 };
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-2" },
      "GET /cases/1": CASE,
      "GET /cases/1/register": {
        items: [item, { ...item, seized_item_id: 2, item_no: "2", written_in_list: "Board resolution No. 4 (synthetic)", tally_id: 2, tally_status: "MATCHED", supply_position: "SUPPLIED", where_found: "IN SUPPLEMENTARY" }, mentioned],
        summary: [{ seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", listed: 3, supplied: 1, partly: 0, probable: 0, not_supplied: 2, not_yet_tallied: 0 }],
        supplied_not_listed: [], retally_queue: [], note: "",
      },
      "GET /cases/1/seizure-check": {
        items: [check, { ...check, seized_item_id: 2, item_no: "2", position: "FOUND", found_by: "the tally's exact rules", check_status: null, check_id: null, near_misses: null, reason: null, times_checked: 0, history: [] },
          { ...check, seized_item_id: 3, item_no: "3", position: "MENTION_ONLY", check_status: "MENTION_ONLY", near_misses: [], times_checked: 1, history: [{ run_id: 2, status: "MENTION_ONLY", at: "2026-12-07T10:00:00Z" }] }],
        memos: [{ seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", items: 3, found: 1, mention_only: 1, not_found: 1, needs_person: 0, not_checked: 0, percent_found: 33, missing: ["1", "3"], to_check: 2,
          times_checked: 2, last_checked_at: "2026-12-07T10:00:00Z" }],
        totals: { items: 3, found: 1, mention_only: 1, not_found: 1, needs_person: 0, not_checked: 0, percent_found: 33, checks_run: 2 },
        found_without_date: [], multiple_documents: [],
        date_near_misses: [{ seized_item_id: 1, memo_no: "PN-1", item_no: "1", description: item.written_in_list, near_miss: check.near_misses[0] }],
        next_steps: { request_from_court: [{ seized_item_id: 1, memo_no: "PN-1", item_no: "1", description: item.written_in_list }], scans_to_check: [] },
        runs: [], running: null, can_run: true, to_check: 2, model: "claude-opus-5-5", effort: "high", rules: "R1-R9",
      },
      "POST /cases/1/seizure-check": { run_id: 3, job_id: 7, articles: 1 },
      "GET /cases/1/seizure-check/estimate": { method: "gathered", memos: 1, articles: 2, articles_per_reading: 5, readings: 1, case_tokens: 1700000, pages_per_article: 90, pages_in_case: 3387, usd_low: 1, usd_high: 3 },
      "POST /cases/1/near-misses/decide": { check_id: 4, index: 0, result: "accepted" },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/register");
    const bar = await screen.findByRole("status", { name: "Check by the office's rules" });
    expect(bar).toHaveTextContent("1 of 3 found (33%)");
    expect(bar).toHaveTextContent("2 checks run so far");

    // Mention only stands on top beside Found and Not found, and filters like them
    const cards = screen.getByRole("group", { name: "Show articles by position" });
    expect(within(cards).getByRole("button", { name: /Found\s*1/ })).toBeInTheDocument();
    expect(within(cards).getByRole("button", { name: /Mention only\s*1/ })).toBeInTheDocument();
    expect(within(cards).getByRole("button", { name: /Not found\s*2/ })).toBeInTheDocument();          // mention only is part of Not found
    await u.click(within(cards).getByRole("button", { name: /Not found\s*2/ }));
    expect(within(screen.getByRole("list", { name: "Seized articles" })).getAllByRole("listitem")).toHaveLength(2);
    await u.click(within(cards).getByRole("button", { name: /Not found\s*2/ }));

    // the whole case: a person says yes first, then the run is queued for every memo
    await u.click(within(bar).getByRole("button", { name: /Check all not found \(2\)/ }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Claude Opus at high effort");
    expect(dialog).toHaveTextContent("five articles of one memo at a time");
    expect(within(dialog).getByRole("radio", { name: /ALIP gathers, Claude decides/ })).toBeChecked();   // the way in use; the full read stays to be chosen
    expect(await within(dialog).findByText(/Estimated cost: about \$1–\$3/)).toBeInTheDocument();
    expect(dialog).toHaveTextContent("about 90 pages for each article out of 3,387");
    await u.click(within(dialog).getByRole("radio", { name: /Claude reads every page/ }));
    expect(dialog).toHaveTextContent("Opus reads all the pages");
    await u.click(within(dialog).getByRole("radio", { name: /ALIP gathers, Claude decides/ }));
    await u.click(within(dialog).getByRole("button", { name: "Start: 2 articles" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/cases/1/seizure-check"))).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ seizure_id: null, method: "gathered" });

    // the article: its position under the rules, with the near miss and why it was rejected
    const list = screen.getByRole("list", { name: "Seized articles" });
    expect(within(list).getByText("Rules: Not found")).toBeInTheDocument();
    expect(within(list).getByText("Searched 2 times by the rules")).toBeInTheDocument();          // how many times it was searched
    expect(within(list).getByRole("button", { name: "Open memo PN-1, item 3: Mention only" })).toBeInTheDocument();
    await u.click(within(list).getByRole("button", { name: "Open memo PN-1, item 1: Not found" }));
    const detail = await screen.findByRole("article", { name: "Memo PN-1, item 1" });
    const verdict = within(detail).getByRole("region", { name: "Check by the office's rules" });
    expect(verdict).toHaveTextContent("Near miss");
    expect(verdict).toHaveTextContent("Searched 2 times by the rules");
    expect(verdict).toHaveTextContent("the document is dated 19/02/2002");
    expect(within(verdict).getByRole("link", { name: "file p. 1" })).toHaveAttribute("href", "/cases/1/books/2/pages/1");
    // a near miss can be accepted from the article's own panel
    await u.click(within(verdict).getByRole("button", { name: /Accept: it is this article/ }));
    const accept = await screen.findByRole("dialog", { name: /Accept: memo PN-1, item 1 is on file p. 1/ });
    await u.click(within(accept).getByRole("button", { name: "Accept as found" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/near-misses/decide"))).toBe(true));
    expect(calls.find((c) => c.path.endsWith("/near-misses/decide"))?.body).toEqual({ check_id: 4, index: 0, accept: true, note: null });
    await u.keyboard("{Escape}");

    // the report of rule R9, with a button for one memo
    await u.click(screen.getByRole("tab", { name: /Rules check report/ }));
    const memos = await screen.findByRole("table", { name: "Memo by memo" });
    const row = within(memos).getByRole("rowheader", { name: "PN-1" }).closest("tr") as HTMLElement;
    expect(row).toHaveTextContent("33%");
    expect(within(row).getByRole("button", { name: "Check (2)" })).toBeInTheDocument();
    const head = within(memos).getAllByRole("columnheader").map((h) => h.textContent);
    expect(head).toEqual(expect.arrayContaining(["Mention only", "Times searched", "Last searched"]));
    expect(screen.getByText(/Not found, with a near miss on the date \(1\)/)).toBeInTheDocument();
    expect(screen.getByText(/Originals to ask the court for/)).toBeInTheDocument();
  });

  it("near misses: memo by memo, article by article, every place together under the memo and item number; accept or set aside", async () => {
    const base = {
      case_id: 1, seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", by_other_agency: null, item_kind: "cheque", listed_copy_kind: "unknown", quantity: null, amount: null,
      pages_stated: null, listed_book_id: 1, listed_page: 7, is_not_specified: false, missing_pages: null, confirmed_by: null, listed_file: "synthetic-bundle.pdf",
      tally_status: "NOT_SUPPLIED", pass_no: null, similarity: null, matched_on: null, seized_text: null, supplied_text: null, supply_position: "NOT SUPPLIED", where_found: "NOT FOUND YET", refs: [],
    };
    const nm = (over: Record<string, unknown>) => ({
      check_id: 4, check_status: "NOT_FOUND", checked_at: "2026-12-07T10:00:00Z", idx: 0, seized_item_id: 1, item_no: "1", description: "Cheque No. 984100 dated 19/03/2002 (synthetic)",
      item_kind: "cheque", item_date_as_written: "19/03/2002", amount_as_written: null, listed_book_id: 1, listed_page: 7, seizure_id: 1, memo_no: "PN-1", memo_date_as_written: "13/09/2002",
      tally_status: "NOT_SUPPLIED", tally_confirmed_by: null, book_id: 2, page: 1, last_page: 1, file_name: "synthetic-later.pdf", place: "supplementary",
      quote: "Original Cheque No. 984100", date_as_written: "19/02/2002", reason: "the document is dated 19/02/2002", decision: null, ...over,
    });
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-2" },
      "GET /cases/1": CASE,
      "GET /cases/1/register": {
        items: [{ ...base, seized_item_id: 1, item_no: "1", written_in_list: "Cheque No. 984100 dated 19/03/2002 (synthetic)", tally_id: 1 },
          { ...base, seized_item_id: 2, item_no: "2", seizure_id: 2, memo_no: "PN-2", written_in_list: "Board resolution No. 4 (synthetic)", tally_id: 2 }],
        summary: [], supplied_not_listed: [], retally_queue: [], note: "",
      },
      "GET /cases/1/near-misses": {
        near_misses: [
          nm({}),
          nm({ idx: 1, book_id: 1, page: 9, last_page: 9, place: "bundle", file_name: "synthetic-bundle.pdf", quote: "Xerox copy of Cheque No. 984100", date_as_written: "", reason: "an undated paper needs a hard key AND one more agreeing field" }),
          nm({ check_id: 5, seized_item_id: 2, item_no: "2", seizure_id: 2, memo_no: "PN-2", description: "Board resolution No. 4 (synthetic)", page: 2, quote: "Board Resolution No. 4",
            decision: { result: "set_aside", by: "reviewer1", note: "another meeting" } }),
        ],
        totals: { near_misses: 3, articles: 2, to_decide: 2, articles_to_decide: 1, accepted: 0, set_aside: 1 },
      },
      "POST /cases/1/near-misses/decide": { check_id: 4, index: 1, result: "accepted" },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/register");
    // shown on the tally itself, not hidden
    const note = await screen.findByRole("status", { name: "Near misses to re-verify" });
    expect(note).toHaveTextContent("2 near misses on 1 articles wait for you.");
    await u.click(within(note).getByRole("button", { name: "See near misses" }));
    const panel = await screen.findByRole("region", { name: "Near misses" });
    // memo by memo, then article by article; both places of item 1 together under its memo and item number
    const article = within(panel).getByRole("listitem", { name: "Memo PN-1, item 1: near misses" });
    expect(article).toHaveTextContent("2 places came close");
    const first = within(article).getByRole("listitem", { name: "Memo PN-1, item 1, place 1 of 2" });
    expect(first).toHaveTextContent("dated 19/02/2002");
    expect(first).toHaveTextContent("Why the rules did not count it: the document is dated 19/02/2002");
    const second = within(article).getByRole("listitem", { name: "Memo PN-1, item 1, place 2 of 2" });
    expect(within(second).getByRole("link", { name: "file p. 9" })).toHaveAttribute("href", "/cases/1/books/1/pages/9");
    expect(within(panel).queryByRole("listitem", { name: "Memo PN-2, item 2: near misses" })).toBeNull();                                  // set aside: not among those to decide
    await u.click(within(panel).getByRole("button", { name: /All \(3\)/ }));
    expect(within(panel).getByRole("listitem", { name: "Memo PN-2, item 2, place 1 of 1" })).toHaveTextContent("Set aside by reviewer1");
    // accept the second place after looking at it
    await u.click(within(second).getByRole("button", { name: /Accept: it is this article/ }));
    const dialog = await screen.findByRole("dialog");
    await u.click(within(dialog).getByRole("button", { name: "Accept as found" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/near-misses/decide"))).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ check_id: 4, index: 1, accept: true, note: null });
    expect(within(panel).getByRole("button", { name: /Download list/ })).toBeInTheDocument();
  });

  it("export: the articles the filters show go to the server for a PDF or a CSV, with the selection in words", async () => {
    const base = {
      case_id: 1, seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", by_other_agency: null, item_kind: "cheque", listed_copy_kind: "unknown", quantity: null, amount: null,
      pages_stated: null, listed_book_id: 1, listed_page: 7, is_not_specified: false, missing_pages: null, confirmed_by: null, listed_file: "synthetic-bundle.pdf",
      pass_no: null, similarity: null, matched_on: null, seized_text: null, supplied_text: null, refs: [],
    };
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-2" },
      "GET /cases/1": CASE,
      "GET /cases/1/register": {
        items: [
          { ...base, seized_item_id: 1, item_no: "1", written_in_list: "Cheque No. 984100 (synthetic)", tally_id: 1, tally_status: "NOT_SUPPLIED", supply_position: "NOT SUPPLIED", where_found: "NOT FOUND YET" },
          { ...base, seized_item_id: 2, item_no: "2", written_in_list: "Board resolution No. 4 (synthetic)", tally_id: 2, tally_status: "MATCHED", supply_position: "SUPPLIED", where_found: "IN SUPPLEMENTARY" },
          { ...base, seized_item_id: 3, item_no: "3", written_in_list: "Contract note No. 7453 (synthetic)", tally_id: 3, tally_status: "NOT_SUPPLIED", supply_position: "NOT SUPPLIED", where_found: "NOT FOUND YET" },
        ],
        summary: [], supplied_not_listed: [], retally_queue: [], note: "",
      },
      "POST /cases/1/export/tally.csv": () => new Response("Memo,Item\nPN-1,1\n", { status: 200, headers: { "Content-Type": "text/csv", "Content-Disposition": 'attachment; filename="tally-case-1.csv"' } }),
      "POST /cases/1/export/tally.pdf": () => new Response("%PDF-1.7", { status: 200, headers: { "Content-Type": "application/pdf", "Content-Disposition": 'attachment; filename="tally-case-1.pdf"' } }),
    });
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() }));
    const u = userEvent.setup();
    renderApp("/cases/1/register");
    const cards = await screen.findByRole("group", { name: "Show articles by position" });
    await u.click(within(cards).getByRole("button", { name: /Not found\s*2/ }));             // select: not found only
    await u.click(screen.getByRole("button", { name: "Export 2 as PDF" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/export/tally.pdf"))).toBe(true));
    const pdf = calls.find((c) => c.path.endsWith("/export/tally.pdf"));
    expect(pdf?.method).toBe("POST");
    expect(pdf?.body).toEqual({ seized_item_ids: [1, 3], selection: "Not found · every memo" });
    await u.click(within(cards).getByRole("button", { name: /Found\s*1/ }));
    await u.click(screen.getByRole("button", { name: /CSV/ }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/export/tally.csv"))).toBe(true));
    expect(calls.find((c) => c.path.endsWith("/export/tally.csv"))?.body).toEqual({ seized_item_ids: [2], selection: "Found · every memo" });
  });

  it("a partly found article can be marked fully found", async () => {
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-2" },
      "GET /cases/1": CASE,
      "GET /cases/1/register": {
        items: [{
          case_id: 1, seizure_id: 1, memo_no: "PN-1", memo_date: "2002-09-13", by_other_agency: null, item_kind: "other", listed_copy_kind: "unknown", quantity: null, amount: null,
          pages_stated: null, listed_book_id: 1, listed_page: 7, is_not_specified: false, missing_pages: "sheets 1 and 5 are not in the files", confirmed_by: "reviewer1",
          listed_file: "synthetic-bundle.pdf", seized_item_id: 9, item_no: "12", written_in_list: "List of the 100 major shareholders (synthetic)", tally_id: 19,
          tally_status: "PARTIAL", pass_no: 5, similarity: null, matched_on: "accepted", seized_text: null, supplied_text: null, supply_position: "PARTLY SUPPLIED",
          where_found: "IN SUPPLEMENTARY", refs: [{ handover_item_id: 7, place: "supplementary", book_id: 2, page_start: 2, page_end: 17, pages: "supplementary pp. 2-17",
            copy_kind: "unknown", received_on: "2003-05-02", description: "Top 100 shareholders", pass_no: 5, similarity: null, matched_on: "accepted", result: "MATCHED" }],
        }],
        summary: [], supplied_not_listed: [], retally_queue: [], note: "",
      },
      "POST /tally/19/confirm": { id: 19, status: "MATCHED" },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/register");
    await u.click(await screen.findByRole("button", { name: "Open memo PN-1, item 12: Partly found" }));
    const detail = await screen.findByRole("article", { name: "Memo PN-1, item 12" });
    expect(within(detail).queryByRole("button", { name: "Mark partly found" })).toBeNull();
    await u.click(within(detail).getByRole("button", { name: /Mark fully found/ }));
    const dialog = await screen.findByRole("dialog", { name: "Mark fully found: memo PN-1, item 12" });
    expect(dialog).toHaveTextContent("sheets 1 and 5 are not in the files");
    await u.click(within(dialog).getByRole("button", { name: "Mark fully found" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/tally/19/confirm"))).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ handover_item_id: null });
  });

  it("conflicts: severity with the rule text, every article with memo, item, page and original/xerox, two page images, four decisions with a note", async () => {
    const article = (id: number, memo: string, item: string, page: number) => ({
      case_id: 1, id_kind: "cheque", value_norm: "984100", value_as_written: "984100", seized_item_id: id, memo_no: memo, item_no: item, copy_kind: "original",
      description: `Cheque No. 984100 (${memo})`, book_id: 1, page_ref: page, file_name: "synthetic-bundle.pdf",
    });
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-3" },
      "GET /cases/1": CASE,
      "GET /cases/1/supplied": [],
      "GET /books/1/pages": [
        { id: 107, file_page: 7, has_image: true },
        { id: 108, file_page: 8, has_image: true },
      ],
      "GET /cases/1/conflicts": {
        seized: [
          {
            case_id: 1, id_kind: "cheque", value_norm: "984100", articles: 2, severity: "HIGH (two originals or two xerox)", where_it_appears: "Memo PN-1 item 1; Memo PN-2 item 4",
            decision_recorded: null, decided_by: null, decision_note: null, articles_detail: [article(1, "PN-1", "1", 7), article(8, "PN-2", "4", 8)],
          },
        ],
        supplied: [],
        decisions: ["same_item", "two_items", "ocr_error", "genuine_irregularity"],
        severity_rule: { LOW: "exactly one original and the rest xerox", HIGH: "two originals, or two copies with no original", REVIEW: "the original/xerox mark of an article is not known" },
      },
      "POST /cases/1/conflicts/decision": { decision: "two_items" },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/conflicts");
    const card = await screen.findByRole("article", { name: "cheque 984100" });
    expect(within(card).getByText("severity: HIGH (two originals or two xerox)")).toHaveClass("badge-bad");
    expect(card).toHaveTextContent("Rule: two originals, or two copies with no original");
    expect(within(card).getAllByRole("row")).toHaveLength(3);
    expect(within(card).getAllByText("original")).toHaveLength(2);
    expect(within(card).getAllByRole("link", { name: "(synthetic-bundle.pdf, p. 7)" })[0]).toHaveAttribute("href", "/cases/1/books/1/pages/7");
    await waitFor(() => expect(within(card).getAllByRole("img")).toHaveLength(2));
    expect(within(card).getAllByRole("img").map((i) => i.getAttribute("src"))).toEqual(["/api/v1/pages/107/image", "/api/v1/pages/108/image"]);
    for (const name of ["Same item (listed twice)", "Two different items", "Reading error (OCR)", "Genuine irregularity"]) {
      expect(within(card).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await u.click(within(card).getByRole("button", { name: "Two different items" }));
    const dialog = await screen.findByRole("dialog");
    await u.type(within(dialog).getByLabelText(/Note/), "two cheques, two memos");
    await u.click(within(dialog).getByRole("button", { name: "Record decision" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ side: "seized", id_kind: "cheque", value_norm: "984100", decision: "two_items", note: "two cheques, two memos" }),
    );
  });
  it("tally, read the other way: every paper in the files, a charge-sheet paper no memo lists among them, confirm a likely one", async () => {
    const paper = { kind_name: "Letter or email", copy_kind: "unknown", book_id: 1, file_name: "synthetic-bundle.pdf", part_code: "M28", received_on: null, position: "" };
    const calls = stubApi({
      "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-4" },
      "GET /cases/1": CASE,
      "GET /cases/1/register": { items: [], summary: [], supplied_not_listed: [], retally_queue: [], note: "" },
      "GET /cases/1/documents-vs-seizure": {
        documents: [
          { ...paper, id: 11, description: "Letter of the bank dated 16/04/2002", page_start: 4, page_end: 4, handed_over_later: false, listed_in: [] },
          { ...paper, id: 12, description: "Board resolution No. 4", page_start: 5, page_end: 6, handed_over_later: true, file_name: "synthetic-supplementary.pdf", book_id: 2,
            listed_in: [{ seized_item_id: 3, tally_id: 9, memo_no: "PN-1", memo_type: null, item_no: "3", written: "Board resolution No. 4 dated 03/07/2002", memo_book_id: 1, memo_page: 7,
              memo_file: "synthetic-bundle.pdf", result: "PROBABLE", matched_on: "similar text", similarity: 0.8, confirmed_by: null }] },
        ],
        totals: { papers: 2, in_a_seizure_memo: 0, likely: 1, in_no_seizure_memo: 1 }, note: "A likely match is a proposal by a machine.",
      },
      "POST /tally/9/confirm": { id: 9, status: "MATCHED" },
    });
    const u = userEvent.setup();
    renderApp("/cases/1/register?see=papers");
    const cards = await screen.findByRole("group", { name: "Show papers by position" });
    expect(within(cards).getByRole("button", { name: /Not in any memo\s*1\s*1 in the charge sheet/ })).toBeInTheDocument();
    await u.click(within(cards).getByRole("button", { name: /Not in any memo/ }));
    const list = screen.getByRole("list", { name: "Papers in the files" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    expect(list).toHaveTextContent("Letter of the bank dated 16/04/2002");
    expect(list).toHaveTextContent("No seizure memo lists it");

    await u.click(within(cards).getByRole("button", { name: /To confirm/ }));
    await u.click(within(screen.getByRole("list", { name: "Papers in the files" })).getByRole("button", { name: /Open the paper/ }));
    const panel = await screen.findByRole("article", { name: "Paper 12" });
    expect(panel).toHaveTextContent("80% alike");
    await u.click(within(panel).getByRole("button", { name: /Confirm: it is this article/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/tally/9/confirm"))).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ handover_item_id: 12 });
  });
});
