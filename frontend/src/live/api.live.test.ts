// @vitest-environment node
/**
 * LIVE: the app's API client (src/api) against the real demo API. Run with `npm run test:live` while
 * backend/scripts/devserver.py is serving on port 8000. These tests WRITE to the synthetic demo case
 * (a status, a chosen reading, an uploaded synthetic PDF, a test user). `devserver.py --fresh` rebuilds it.
 */
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { api, ApiError, setCsrfToken, upload } from "../api/client";
import * as ep from "../api/endpoints";
import type { CaseDetail } from "../api/types";
import { dropSession, installLive, serverIsUp, sleep, actAsNobody, actAs } from "./harness";

const refused = async (p: Promise<unknown>): Promise<ApiError> => {
  const err = await p.then(
    () => null,
    (e: unknown) => e,
  );
  expect(err).toBeInstanceOf(ApiError);
  return err as ApiError;
};

let caseId = 0;
let demo: CaseDetail;
let naCode = "";
const NOTE = "live test: set from the front-end client";
const stamp = Date.now().toString(36);

beforeAll(async () => {
  installLive();
  if (!(await serverIsUp())) throw new Error("The demo API is not running on port 8000. Start backend/scripts/devserver.py first.");
  await actAs("reviewer");
  const cases = await ep.listCases();
  const found = cases.find((c) => c.label.startsWith("SYNTHETIC DEMO CASE"));
  if (!found) throw new Error("The synthetic demo case is missing. Start devserver.py with --fresh.");
  caseId = found.id;
  demo = await ep.getCase(caseId);
});

describe("auth contract", () => {
  it("without a session every read answers 401 with the server's sentence", async () => {
    actAsNobody();
    const err = await refused(ep.listCases());
    expect(err.status).toBe(401);
    expect(err.detail).toBe("Please sign in.");
  });

  it("a wrong password is refused with a reason", async () => {
    actAsNobody();
    const err = await refused(ep.login("reader", "not-the-password"));
    expect(err.status).toBe(401);
    expect(err.detail.length).toBeGreaterThan(3);
  });

  it("/auth/me restores the user and the CSRF token from the cookie alone", async () => {
    const user = await actAs("reviewer");
    setCsrfToken(null); // as after a page reload: memory is empty, the HttpOnly cookie remains
    const session = await ep.me();
    expect(session.user).toEqual(user);
    expect(session.csrf_token).toBeTruthy();
    const span = (await ep.bookSpans(demo.books[0]!.id))[0]!;
    await expect(ep.updateSpan(span.id, { note: span.note })).resolves.toMatchObject({ id: span.id }); // a write works again
  });

  it("a write without the CSRF token is refused (403)", async () => {
    await actAs("reviewer");
    setCsrfToken(null);
    const err = await refused(api.post(`/cases/${caseId}/retally`));
    expect(err.status).toBe(403);
    expect(err.detail).toMatch(/Security token/);
    await ep.me();
  });
});

describe("reader: reads everything, writes nothing", () => {
  it("can call every read the screens use", async () => {
    const user = await actAs("reader");
    expect(user.role).toBe("reader");
    const cases = await ep.listCases();
    expect(cases.find((c) => c.id === caseId)).toMatchObject({ books: expect.any(Number), pages: expect.any(Number), reports: expect.any(Number), open_issues: expect.any(Number) });
    const c = await ep.getCase(caseId);
    expect(c.books.length).toBeGreaterThanOrEqual(2);
    expect(c.books[0]!.sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(c.reports[0]!.extents[0]).toMatchObject({ start_page: expect.any(Number), file_name: expect.any(String) });
    const checks = await ep.checkSummary(caseId);
    expect(checks.checks).toHaveLength(15);
    expect(checks.checks[0]).toMatchObject({ check: expect.any(String), rows_found: expect.any(Number), meaning: expect.any(String) });
    const jobs = await ep.caseJobs(caseId);
    expect((await ep.getJob(jobs[0]!.id)).events.length).toBeGreaterThan(0);
    const book = await ep.getBook(c.books[0]!.id);
    expect(book.coverage).toMatchObject({ pages_in_book: 12, balanced: expect.any(Boolean), not_finished_because: expect.any(Array) });
    expect(book.index.length).toBeGreaterThan(0);
    expect(book.offset_runs.length).toBeGreaterThan(0);
    const pages = await ep.bookPages(book.id);
    expect(pages).toHaveLength(12);
    const ocr = await ep.pageOcr(pages[8]!.id);
    expect(ocr.readings.map((r) => r.engine).sort()).toEqual(["paddle", "pdftext"]);
    expect(ocr.disagreements[0]).toMatchObject({ is_digit: true, reading_1: "984100", reading_2: "984106" });
    expect(ocr.disagreements[0]!.word_box).toMatch(/^[\d.]+,[\d.]+,[\d.]+,[\d.]+$/);
    const image = await fetch(`/api/v1/pages/${pages[0]!.id}/image`);
    expect(image.status).toBe(200);
    expect(image.headers.get("content-type")).toBe("image/png");
    expect((await ep.bookCoverage(book.id)).pages).toMatchObject({ x99: expect.any(Array), not_confirmed: expect.any(Array) });
    expect((await ep.bookSpans(book.id)).length).toBeGreaterThan(5);
    const codes = await ep.segmentCodes();
    expect(codes.codes).toHaveLength(54);
    expect(codes.statuses.map((s) => s.status).sort()).toEqual(["COPY_ONLY", "ERROR", "LATE", "MISFILED", "MISSING", "NA", "NOT_REPEATED", "PARTIAL", "PRESENT"]);
    const board = await ep.statusBoard(caseId);
    expect(board.codes).toHaveLength(33);
    expect(board.expected_cells - board.decided_cells).toBe(board.to_be_decided);
    const issues = await ep.listIssues(caseId, { status: "all" });
    expect(issues.items.length).toBeGreaterThan(5);
    expect(issues.open_by_kind[0]).toMatchObject({ kind: expect.any(String), n: expect.any(Number) });
    const tables = await ep.factTables();
    expect(tables).toHaveLength(22);
    expect(await ep.factCounts(caseId)).toHaveLength(22);
    expect((await ep.facts(caseId, "charge_sheet_accused", false))[0]).toMatchObject({ value_as_written: expect.any(String), page_ref: expect.any(Number), file_name: expect.any(String) });
    expect((await ep.headerSources(caseId)).length).toBeGreaterThan(0);
    const memos = await ep.seizures(caseId);
    expect(memos[0]!.items[0]).toMatchObject({ description: expect.any(String), copy_kind: expect.stringMatching(/original|xerox|unknown/), page_ref: expect.any(Number) });
    expect((await ep.supplied(caseId)).length).toBeGreaterThan(0);
    const reg = await ep.register(caseId);
    expect(reg.items[0]).toMatchObject({ supply_position: expect.any(String), where_found: expect.any(String), refs: expect.any(Array) });
    expect(reg.items.some((i) => (i.tally_status as string) === "DUPLICATE")).toBe(false);
    const conflicts = await ep.conflicts(caseId);
    expect(conflicts.decisions).toEqual(["same_item", "two_items", "ocr_error", "genuine_irregularity"]);
    expect(Object.keys(conflicts.severity_rule).sort()).toEqual(["HIGH", "LOW", "REVIEW"]);
    const law = await ep.lawSections();
    expect(law.sections.length).toBeGreaterThan(10);
    expect(law.note).toMatch(/verify/);
  });

  it("search: the demo embedder says semantic is false and every hit carries its score parts and a file-page citation", async () => {
    await actAs("reader");
    const r = await ep.search(caseId, { q: "cheque 984100", mode: "hybrid" });
    expect(r.semantic).toBe(false);
    expect(r.hits.length).toBeGreaterThan(0);
    for (const h of r.hits) {
      expect(h.citation).toBe(`(${h.file_name}, p. ${h.page_start})`);
      expect(Object.keys(h.score_parts).length).toBeGreaterThan(0);
      if (h.score_parts.dense) expect(typeof h.score_parts.dense.score).toBe("number");
    }
    expect(r.hits[0]!.score_parts.exact?.matched).toContain("984100");
    for (const mode of ["exact", "semantic"]) expect((await ep.search(caseId, { q: "cheque", mode, book_id: demo.books[0]!.id, segment_code: "M33" })).mode).toBe(mode);
  });

  it("every write is refused with 403 and the role named", async () => {
    await actAs("reader");
    const span = (await ep.bookSpans(demo.books[0]!.id))[0]!;
    for (const attempt of [
      () => ep.confirmSpan(span.id),
      () => ep.createCase({ label: "must not exist", court: null, notes: null }),
      () => ep.setStatus(demo.reports[0]!.id, "M05", { status: "MISSING", other_charge_sheet_id: null, note: null }),
      () => ep.retally(caseId),
      () => ep.verifyFile(demo.books[0]!.id),
    ]) {
      const err = await refused(attempt());
      expect(err.status).toBe(403);
      expect(err.detail).toBe("This action needs the reviewer role.");
    }
    expect((await refused(ep.listUsers())).detail).toBe("This action needs the administrator role.");
    expect((await ep.listCases()).some((c) => c.label === "must not exist")).toBe(false);
  });

  it("the Word and PDF exports download as real files", async () => {
    await actAs("reader");
    const docx = await ep.exportNotSupplied(caseId, "docx");
    expect(docx.fileName).toBe(`not-supplied-case-${caseId}.docx`);
    expect(new TextDecoder("latin1").decode((await docx.blob.arrayBuffer()).slice(0, 2))).toBe("PK");
    const pdf = await ep.exportNotSupplied(caseId, "pdf");
    expect(pdf.fileName).toBe(`not-supplied-case-${caseId}.pdf`);
    expect(new TextDecoder("latin1").decode((await pdf.blob.arrayBuffer()).slice(0, 5))).toBe("%PDF-");
    expect(pdf.blob.size).toBeGreaterThan(500);
  });
});

describe("reviewer: the decisions of the review screens", () => {
  it("confirms a span, takes the confirmation back, creates a span and rejects it", async () => {
    await actAs("reviewer");
    const bookId = demo.books[0]!.id;
    const before = await ep.bookSpans(bookId);
    const open = before.find((s) => !s.confirmed_by && s.code !== "X99");
    expect(open, "the demo book should have a span not yet confirmed").toBeDefined();
    const confirmed = await ep.confirmSpan(open!.id);
    expect(confirmed.confirmed_by).toBe("reviewer");
    const undone = await ep.unconfirmSpan(open!.id, "live test: restoring the demo state");
    expect(undone.confirmed_by).toBeNull();

    const made = await ep.createSpan(bookId, { code: "X04", start_page: 10, end_page: 10, region: "top", charge_sheet_id: null, parent_span_id: null, note: "live test span", confirm: false });
    expect(made).toMatchObject({ code: "X04", start_page: 10, region: "top", confirmed_by: null, suggested_by: "reviewer" });
    const edited = await ep.updateSpan(made.id, { region: "bottom", note: "live test span, edited" });
    expect(edited).toMatchObject({ region: "bottom", confirmed_by: "reviewer" });
    expect(await ep.rejectSpan(made.id, "live test: removing the test span")).toEqual({ status: "rejected" });
    expect((await ep.bookSpans(bookId)).some((s) => s.id === made.id)).toBe(false);

    const outside = await refused(ep.createSpan(bookId, { code: "X04", start_page: 12, end_page: 99, region: "full", charge_sheet_id: null, parent_span_id: null, note: null }));
    expect(outside.status).toBe(422);
    expect(outside.rule).toBe("check_span_outside_book");
    expect(outside.detail).toMatch(/between 1 and 12/);
  });

  it("MISFILED without the other report is refused by the database, with its reason and the rule segment_status_check", async () => {
    await actAs("reviewer");
    const board = await ep.statusBoard(caseId);
    const report = board.reports[0]!;
    const decided = new Set(board.cells.filter((c) => c.charge_sheet_id === report.id).map((c) => c.code));
    const code = board.codes.find((c) => !decided.has(c.code)) ?? board.codes[0]!;
    const err = await refused(ep.setStatus(report.id, code.code, { status: "MISFILED", other_charge_sheet_id: null, note: null }));
    expect(err.status).toBe(409);
    expect(err.rule).toBe("segment_status_check");
    expect(err.detail).toMatch(/segment_status/);
    console.log(`[live] MISFILED without other report on ${code.code}: HTTP ${err.status} detail=${JSON.stringify(err.detail)} rule=${err.rule}`);
    const after = await ep.statusBoard(caseId);
    expect(after.cells.find((c) => c.code === code.code && c.charge_sheet_id === report.id)?.status).not.toBe("MISFILED");
  });

  it("sets a status the database accepts, and it shows on the board in the reviewer's name", async () => {
    await actAs("reviewer");
    const board = await ep.statusBoard(caseId);
    const report = board.reports[0]!;
    const mine = board.cells.find((c) => c.charge_sheet_id === report.id && c.note === NOTE);
    const decided = new Set(board.cells.filter((c) => c.charge_sheet_id === report.id).map((c) => c.code));
    naCode = mine?.code ?? board.codes.filter((c) => !decided.has(c.code) && !c.in_form_column).at(-1)!.code;
    const saved = await ep.setStatus(report.id, naCode, { status: "NA", other_charge_sheet_id: null, note: NOTE });
    expect(saved).toMatchObject({ status: "NA", confirmed_by: "reviewer" });
    const cell = (await ep.statusBoard(caseId)).cells.find((c) => c.code === naCode && c.charge_sheet_id === report.id);
    expect(cell).toMatchObject({ status: "NA", note: NOTE, confirmed_by: "reviewer" });
    console.log(`[live] status ${naCode} set to NA for report ${report.label}; board now has ${board.decided_cells + (mine ? 0 : 1)} decided cells`);
    const present = await refused(ep.setStatus(report.id, naCode, { status: "PRESENT", other_charge_sheet_id: null, note: null }));
    expect(present.rule).toBe("check_status_without_span");
  });

  it("chooses an OCR reading; the readings themselves stay, and the linked issue is closed", async () => {
    await actAs("reviewer");
    const pages = await ep.bookPages(demo.books[0]!.id);
    const page = pages.find((p) => p.file_page === 7)!;
    const before = await ep.pageOcr(page.id);
    const d = before.disagreements[0]!;
    const chosen = await ep.chooseReading(d.id, d.reading_1);
    expect(chosen).toMatchObject({ chosen_reading: "984100", resolved_by: "reviewer", reading_1: "984100", reading_2: "984106" });
    const after = await ep.pageOcr(page.id);
    expect(after.disagreements[0]).toMatchObject({ chosen_reading: "984100", issue_status: "resolved" });
    expect(after.readings.map((r) => r.text)).toEqual(before.readings.map((r) => r.text));
  });

  it("resolves an issue with a note and reopens it", async () => {
    await actAs("reviewer");
    const list = await ep.listIssues(caseId, { status: "open", kind: "printed_page_not_found" });
    const issue = list.items[0];
    expect(issue, "an open printed_page_not_found issue").toBeDefined();
    expect(await ep.decideIssue(issue!.id, "resolved", "live test")).toMatchObject({ status: "resolved", resolved_by: "reviewer", resolution_note: "live test" });
    expect(await ep.decideIssue(issue!.id, "open", null)).toMatchObject({ status: "open", resolved_by: null });
  });

  it("corrects a printed page number and puts it back", async () => {
    await actAs("reviewer");
    const page = (await ep.bookPages(demo.books[0]!.id)).find((p) => p.file_page === 11)!;
    expect(await ep.setPrintedNumber(page.id, 13)).toMatchObject({ printed_page: 13, printed_page_source: "person" });
    expect(await ep.setPrintedNumber(page.id, page.printed_page)).toMatchObject({ printed_page: page.printed_page });
  });

  it("confirms an extracted value; a value whose page is outside its span is refused with the rule", async () => {
    await actAs("reviewer");
    const rows = await ep.facts(caseId, "charge_sheet_accused", false);
    const row = rows[0]!;
    expect(await ep.confirmFact(caseId, "charge_sheet_accused", row.id)).toMatchObject({ id: row.id, confirmed_by: "reviewer" });
    const err = await refused(ep.addFact(caseId, "charge_sheet_accused", { span_id: row.span_id!, page_ref: 12, value_as_written: "live test", values: { list: "SENT_UP", name: "Live Test" }, supersedes: null }));
    expect(err.status).toBe(422);
    expect(err.rule).toBe("check_fact_page_outside_span");
  });

  it("Mark finished is refused by the database gate, with its reason; Verify file says the original is unchanged", async () => {
    await actAs("reviewer");
    const err = await refused(ep.finishBook(demo.books[0]!.id));
    expect(err.status).toBe(409);
    expect(err.rule).toBe("book_finish_gate");
    console.log(`[live] finish refused: detail=${JSON.stringify(err.detail)} rule=${err.rule}`);
    expect(await ep.verifyFile(demo.books[0]!.id)).toMatchObject({ file_present: true, unchanged: true, sha256: demo.books[0]!.sha256 });
  });

  it("confirms a report boundary again, and refuses pages outside the file", async () => {
    await actAs("reviewer");
    const extent = demo.reports[0]!.extents[0]!;
    expect(await ep.confirmBoundary(extent.id, {})).toMatchObject({ id: extent.id, start_page: extent.start_page, end_page: extent.end_page, confirmed_by: "reviewer" });
    const err = await refused(ep.confirmBoundary(extent.id, { end_page: 999 }));
    expect(err.status).toBe(422);
  });

  it("uploads a supplementary PDF (report and date required), sees its job, and a second upload of the same file is refused", async () => {
    await actAs("reviewer");
    const root = resolve(process.cwd(), "..");
    const python = join(root, "backend", ".venv", "Scripts", "python.exe");
    const out = join(tmpdir(), `alip-live-${stamp}.pdf`);
    try {
      execFileSync(python, ["-c", "import sys; sys.path.insert(0,'backend'); from tests import synth; synth.write_pdf(__import__('pathlib').Path(sys.argv[1]), synth.SUPPLEMENTARY_PAGES)", out], { cwd: root });
      const file = new File([readFileSync(out)], `live-test-${stamp}.pdf`, { type: "application/pdf" });

      const form = new FormData(); // what the server says when the two required fields are absent
      form.append("file", file);
      const missing = await refused(upload(`/cases/${caseId}/books/supplementary`, form));
      expect(missing.status).toBe(422);
      expect(missing.detail).toMatch(/for_charge_sheet_id|received_on/);

      const future = await refused(ep.uploadSupplementary(caseId, file, demo.reports[0]!.id, "2999-01-01"));
      expect(future.detail).toBe("The date received cannot be in the future.");

      const progress: number[] = [];
      const book = await ep.uploadSupplementary(caseId, file, demo.reports[0]!.id, "2003-06-01", (f) => progress.push(f));
      expect(book).toMatchObject({ kind: "supplementary", page_count: 3, received_on: "2003-06-01", for_charge_sheet_id: demo.reports[0]!.id, job_id: expect.any(Number) });
      expect(progress.length).toBeGreaterThan(0);

      const again = await refused(ep.uploadSupplementary(caseId, file, demo.reports[0]!.id, "2003-06-01"));
      expect(again.status).toBe(409);
      expect(again.rule).toBe("book_case_id_sha256_key");

      let job = await ep.getJob(book.job_id as number);
      for (let i = 0; i < 60 && (job.status === "queued" || job.status === "running"); i++) {
        await sleep(1000);
        job = await ep.getJob(book.job_id as number);
      }
      console.log(`[live] upload: book ${String(book.id)} job ${job.id} ended as ${job.status} at stage ${String(job.stage)} with ${job.events.length} events`);
      expect(["waiting_review", "done"]).toContain(job.status);
      expect(job.events.some((e) => e.level === "ok" && typeof e.stats?.seconds === "number")).toBe(true);
      expect((await ep.getCase(caseId)).books.some((b) => b.id === book.id && b.file_name === `live-test-${stamp}.pdf`)).toBe(true);
    } finally {
      if (existsSync(out)) rmSync(out);
    }
  });

  it("runs the tally again (or is told it is already queued)", async () => {
    await actAs("reviewer");
    const result = await ep.retally(caseId).then(
      (r) => r,
      (e: unknown) => e as ApiError,
    );
    if (result instanceof ApiError) expect(result.detail).toBe("The tally is already queued or running for this case.");
    else expect(result.job_id).toEqual(expect.any(Number));
    const reg = await ep.register(caseId);
    const matched = reg.items.find((i) => i.tally_status === "MATCHED");
    expect(matched?.refs[0]).toMatchObject({ book_id: expect.any(Number), page_start: expect.any(Number), copy_kind: expect.any(String) });
    const open = reg.items.find((i) => i.refs.length === 0 && i.tally_id != null);
    if (open) {
      const err = await refused(ep.setPartial(open.tally_id!, "live test"));
      expect(err.rule).toBe("tally_check2");
      const noMatch = await refused(ep.confirmMatch(open.tally_id!, null));
      expect(noMatch.status).toBe(422);
    }
  });

  it("a conflict decision for an identifier that is not in conflict is refused", async () => {
    await actAs("reviewer");
    const err = await refused(ep.decideConflict(caseId, { side: "seized", id_kind: "cheque", value_norm: "no-such-value", decision: "two_items", note: "live test" }));
    expect(err.status).toBe(404);
    const bad = await refused(ep.decideConflict(caseId, { side: "seized", id_kind: "cheque", value_norm: "984100", decision: "duplicate", note: null }));
    expect(bad.rule).toBe("conflict_decision_decision_check");
  });

  it("a reviewer cannot use the administrator screens", async () => {
    await actAs("reviewer");
    for (const attempt of [() => ep.listUsers(), () => ep.auditLog({}), () => ep.auditVerify(), () => ep.listMembers(caseId), () => ep.lawVerify(1), () => ep.reopenBook(demo.books[0]!.id, "live test")]) {
      const err = await refused(attempt());
      expect(err.status).toBe(403);
      expect(err.detail).toBe("This action needs the administrator role.");
    }
  });
});

describe("administrator", () => {
  const username = `live-${stamp}`;
  const first = `First-pass-${stamp}-Aa1`;
  const second = `Second-pass-${stamp}-Bb2`;

  it("creates a user, who must change the password before anything else", async () => {
    await actAs("administrator");
    const weak = await refused(ep.createUser({ username: `weak-${stamp}`, full_name: "Weak", role: "reader", password: "short" }));
    expect(weak.status).toBe(422);
    expect(weak.detail).toMatch(/at least 12 characters/);
    const made = await ep.createUser({ username, full_name: "Live Test User", role: "reader", password: first });
    expect(made).toMatchObject({ username, role: "reader", is_active: true, must_change_password: true });
    const taken = await refused(ep.createUser({ username, full_name: "Again", role: "reader", password: first }));
    expect(taken.rule).toBe("app_user_username_key");

    const user = await actAs(username, { username, password: first });
    expect(user.must_change_password).toBe(true);
    const blocked = await refused(ep.listCases());
    expect(blocked.status).toBe(403);
    expect(blocked.detail).toBe("Change your password before doing anything else.");
    const wrong = await refused(ep.changePassword("not-it", second));
    expect(wrong.detail).toBe("The current password is wrong.");
    expect(await ep.changePassword(first, second)).toEqual({ status: "password changed; sign in again" });
    expect((await refused(ep.me())).status).toBe(401); // the old session is over
    dropSession(username);
    const back = await actAs(username, { username, password: second });
    expect(back.must_change_password).toBe(false);
    expect(await ep.listCases()).toEqual([]); // a new reader is a member of no case
  });

  it("adds the user to the case and removes them; changes the role; resets the password; deactivates", async () => {
    await actAs("administrator");
    const users = await ep.listUsers();
    const made = users.find((u) => u.username === username)!;
    expect(await ep.addMember(caseId, made.id)).toEqual({ status: "added" });
    expect((await ep.listMembers(caseId)).some((m) => m.id === made.id)).toBe(true);
    expect(await ep.removeMember(caseId, made.id)).toEqual({ status: "removed" });
    expect((await ep.listMembers(caseId)).some((m) => m.id === made.id)).toBe(false);
    expect(await ep.changeUser(made.id, { role: "reviewer" })).toMatchObject({ role: "reviewer" });
    expect(await ep.changeUser(made.id, { new_password: `Third-pass-${stamp}-Cc3` })).toMatchObject({ must_change_password: true });
    expect(await ep.changeUser(made.id, { is_active: false })).toMatchObject({ is_active: false });
    const self = users.find((u) => u.username === "admin")!;
    const last = await refused(ep.changeUser(self.id, { is_active: false }));
    expect(last.detail).toMatch(/last active administrator/);
  });

  it("reads the audit log with filters and pages through it by next_before_id; the chain is intact", async () => {
    await actAs("administrator");
    const page1 = await ep.auditLog({ limit: 5 });
    expect(page1.items).toHaveLength(5);
    expect(page1.next_before_id).toBe(page1.items[4]!.id);
    const page2 = await ep.auditLog({ limit: 5, before_id: page1.next_before_id });
    expect(page2.items[0]!.id).toBeLessThan(page1.items[4]!.id);
    const status = await ep.auditLog({ action: "status.set", case_id: caseId, actor: "reviewer", limit: 50 });
    expect(status.items.length).toBeGreaterThan(0);
    expect(status.items[0]).toMatchObject({ action: "status.set", actor: "reviewer", after: expect.objectContaining({ status: "NA", code: naCode }) });
    const verify = await ep.auditVerify();
    expect(verify).toMatchObject({ intact: true, broken: [] });
    expect(verify.rows).toBeGreaterThan(20);
  });

  it("law: an unknown section cannot be marked verified; reopening a book that is not finished is answered by the server", async () => {
    await actAs("administrator");
    const err = await refused(ep.lawVerify(999999));
    expect(err.status).toBe(404);
    expect(err.detail).toBe("No such section.");
    const law = await ep.lawSections();
    expect(law.sections.every((s) => typeof s.verified === "boolean")).toBe(true);
    const short = await refused(ep.reopenBook(demo.books[0]!.id, "x"));
    expect(short.status).toBe(422);
  });
});
