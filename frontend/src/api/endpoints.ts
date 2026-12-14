/** One typed function per API route the screens use. Paths are relative to /api/v1. */
import { api, download, downloadPost, setCsrfToken, upload } from "./client";
import type * as T from "./types";

type Status = { status: string };

// ---------------------------------------------------------------- auth
export async function login(username: string, password: string): Promise<T.Session> {
  const session = await api.post<T.Session>("/auth/login", { username, password });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function me(): Promise<T.Session> {
  const session = await api.get<T.Session>("/auth/me");
  setCsrfToken(session.csrf_token);
  return session;
}

export async function logout(): Promise<void> {
  try {
    await api.post<Status>("/auth/logout");
  } finally {
    setCsrfToken(null);
  }
}

export const changePassword = (current_password: string, new_password: string) =>
  api.post<Status>("/auth/change-password", { current_password, new_password });

// ---------------------------------------------------------------- admin
export const listUsers = () => api.get<T.AdminUser[]>("/admin/users");
export const createUser = (body: { username: string; full_name: string; role: T.Role; password: string }) =>
  api.post<T.AdminUser>("/admin/users", body);
export const changeUser = (id: number, body: { role?: T.Role; is_active?: boolean; new_password?: string }) =>
  api.patch<T.AdminUser>(`/admin/users/${id}`, body);
export const listMembers = (caseId: number) => api.get<T.CaseMember[]>(`/cases/${caseId}/members`);
export const addMember = (caseId: number, user_id: number) => api.post<Status>(`/cases/${caseId}/members`, { user_id });
export const removeMember = (caseId: number, userId: number) => api.del<Status>(`/cases/${caseId}/members/${userId}`);
export const auditLog = (q: { case_id?: number | null; actor?: string; action?: string; limit?: number; before_id?: number | null }) =>
  api.get<T.AuditPage>("/admin/audit", q);
export const auditVerify = () => api.get<T.AuditVerify>("/admin/audit/verify");

// ---------------------------------------------------------------- law
export const lawSections = () => api.get<T.Law>("/law/sections");
export const lawVerify = (id: number) => api.post<T.LawSection>(`/law/sections/${id}/verify`);

// ---------------------------------------------------------------- cases and books
export const listCases = () => api.get<T.CaseListItem[]>("/cases");
export const overview = () => api.get<T.Overview>("/overview");
export const processing = () => api.get<T.Processing>("/processing");
export const createCase = (body: { label: string; court: string | null; notes: string | null }) =>
  api.post<T.CaseListItem>("/cases", body);
export const getCase = (caseId: number) => api.get<T.CaseDetail>(`/cases/${caseId}`);
export const caseIndex = (caseId: number) => api.get<T.CaseIndex>(`/cases/${caseId}/index`);
export const reconciliation = (caseId: number) => api.get<T.Reconciliation>(`/cases/${caseId}/reconciliation`);
export const papersVsSeizure = (caseId: number) => api.get<T.PapersVsSeizure>(`/cases/${caseId}/documents-vs-seizure`);
export const completeness = (caseId: number) => api.get<T.Completeness>(`/cases/${caseId}/completeness`);
export const checkSummary = (caseId: number) => api.get<T.CheckSummary>(`/cases/${caseId}/check-summary`);
export const caseJobs = (caseId: number) => api.get<T.JobSummary[]>(`/cases/${caseId}/jobs`);
export const getJob = (jobId: number) => api.get<T.JobDetail>(`/jobs/${jobId}`);

/** Which charge sheets a file is under now, and a person's word on which it holds (D-48). Nothing is read again. */
export const chargeSheetsOf = (bookId: number) => api.get<{ book_id: number; page_count: number; charge_sheets: (T.SaidSheet & { confirmed_by: string | null })[] }>(`/books/${bookId}/charge-sheets`);
export const sayChargeSheets = (bookId: number, sheets: T.SaidSheet[]) =>
  api.put<{ charge_sheets: { label: string; start_page: number; end_page: number }[]; pages_of_no_charge_sheet: [number, number][]; moved: Record<string, number> }>(`/books/${bookId}/charge-sheets`, { charge_sheets: sheets });

export function uploadChargeSheet(caseId: number, file: File, onProgress?: (f: number) => void, said?: T.SaidSheet[]) {
  const form = new FormData();
  form.append("file", file);
  if (said && said.length > 0) form.append("charge_sheets", JSON.stringify({ charge_sheets: said }));
  return upload<T.UploadedBook>(`/cases/${caseId}/books`, form, onProgress);
}

export function uploadSupplementary(caseId: number, file: File, forChargeSheetId: number, receivedOn: string, onProgress?: (f: number) => void) {
  const form = new FormData();
  form.append("file", file);
  form.append("for_charge_sheet_id", String(forChargeSheetId));
  form.append("received_on", receivedOn);
  return upload<T.UploadedBook>(`/cases/${caseId}/books/supplementary`, form, onProgress);
}

export const getBook = (bookId: number) => api.get<T.BookDetail>(`/books/${bookId}`);
export const bookPages = (bookId: number) => api.get<T.PageRow[]>(`/books/${bookId}/pages`);
export const bookCoverage = (bookId: number) => api.get<T.CoverageWithPages>(`/books/${bookId}/coverage`);
export const continueBook = (bookId: number) => api.post<{ job_id: number }>(`/books/${bookId}/continue`);
export const finishBook = (bookId: number) => api.post<T.BookSummary>(`/books/${bookId}/finish`);
export const reopenBook = (bookId: number, reason: string) => api.post<Status>(`/books/${bookId}/reopen`, { reason });
/** Administrators only. Deletes the file and everything read from it; `confirm` must be the file name. */
export const deleteBook = (bookId: number, confirm: string) =>
  api.post<{ deleted: string; rows_removed: Record<string, number> }>(`/books/${bookId}/delete`, { confirm });
/** Administrators only. Deletes the whole case; `confirm` must be the case label. */
export const deleteCase = (caseId: number, confirm: string) =>
  api.post<{ deleted: string; files_deleted: number; rows_removed: Record<string, number> }>(`/cases/${caseId}/delete`, { confirm });
export const verifyFile = (bookId: number) => api.get<T.VerifyFile>(`/books/${bookId}/verify-file`);
export const pageOcr = (pageId: number) => api.get<T.PageOcr>(`/pages/${pageId}/ocr`);
export const segmentCodes = () => api.get<T.SegmentCodes>("/segment-codes");

export const search = (caseId: number, q: { q: string; mode: string; book_id?: number | null; charge_sheet_id?: number | null; segment_code?: string | null }) =>
  api.get<T.SearchResult>(`/cases/${caseId}/search`, q);

// ---------------------------------------------------------------- review
export interface ReportInput {
  book_id: number;
  start_page: number;
  end_page: number;
  label: string;
  fir_no: string;
  report_type: string;
  report_no: string | null;
  report_date: string | null;
  supplements_id: number | null;
  known_from_summary_only: boolean;
}
export const addReport = (caseId: number, body: ReportInput) => api.post<T.Report>(`/cases/${caseId}/reports`, body);
export const confirmBoundary = (extentId: number, body: { start_page?: number; end_page?: number }) =>
  api.post<T.Extent>(`/extents/${extentId}/confirm`, body);
export const rejectBoundary = (extentId: number, reason: string | null) => api.post<Status>(`/extents/${extentId}/reject`, { reason });

export const bookSpans = (bookId: number) => api.get<T.Span[]>(`/books/${bookId}/spans`);
export const createSpan = (bookId: number, body: T.SpanInput) => api.post<T.Span>(`/books/${bookId}/spans`, body);
export const updateSpan = (spanId: number, body: Partial<T.SpanInput>) => api.patch<T.Span>(`/spans/${spanId}`, body);
export const confirmSpan = (spanId: number) => api.post<T.Span>(`/spans/${spanId}/confirm`);
export const unconfirmSpan = (spanId: number, reason: string | null) => api.post<T.Span>(`/spans/${spanId}/unconfirm`, { reason });
export const rejectSpan = (spanId: number, reason: string | null) => api.post<Status>(`/spans/${spanId}/reject`, { reason });
export const joinSpan = (spanId: number, reason: string | null) => api.post<T.Span>(`/spans/${spanId}/join`, { reason });

export const statusBoard = (caseId: number) => api.get<T.StatusBoard>(`/cases/${caseId}/status-board`);
export const setStatus = (reportId: number, code: string, body: { status: string; other_charge_sheet_id: number | null; note: string | null }) =>
  api.put<T.BoardCell>(`/reports/${reportId}/status/${encodeURIComponent(code)}`, body);

export const listIssues = (caseId: number, q: { status: string; kind?: string | null; book_id?: number | null }) =>
  api.get<T.IssueList>(`/cases/${caseId}/issues`, q);
export const decideIssue = (issueId: number, decision: "resolved" | "rejected" | "open", note: string | null) =>
  api.post<T.Issue>(`/issues/${issueId}/resolve`, { decision, note });
export const chooseReading = (disagreementId: number, chosen_reading: string) =>
  api.post<T.Disagreement>(`/disagreements/${disagreementId}/choose`, { chosen_reading });
export const setPrintedNumber = (pageId: number, printed_page: number | null) =>
  api.patch<T.PageRow>(`/pages/${pageId}/printed-number`, { printed_page });

export const factTables = () => api.get<T.FactTable[]>("/facts/tables");
export const factCounts = (caseId: number) => api.get<T.FactCount[]>(`/cases/${caseId}/facts`);
export const facts = (caseId: number, table: string, includeSuperseded: boolean) =>
  api.get<T.FactRow[]>(`/cases/${caseId}/facts/${encodeURIComponent(table)}`, { include_superseded: includeSuperseded });
export interface FactInput {
  span_id: number;
  page_ref: number;
  value_as_written: string;
  values: Record<string, T.Json>;
  supersedes: number | null;
}
export const addFact = (caseId: number, table: string, body: FactInput) =>
  api.post<T.FactRow>(`/cases/${caseId}/facts/${encodeURIComponent(table)}`, body);
export const confirmFact = (caseId: number, table: string, factId: number) =>
  api.post<T.FactRow>(`/cases/${caseId}/facts/${encodeURIComponent(table)}/${factId}/confirm`);
export const headerSources = (caseId: number) => api.get<T.HeaderSource[]>(`/cases/${caseId}/header-sources`);

// ---------------------------------------------------------------- evidence
export const seizures = (caseId: number) => api.get<T.SeizureMemo[]>(`/cases/${caseId}/seizures`);
export const supplied = (caseId: number) => api.get<T.SuppliedItem[]>(`/cases/${caseId}/supplied`);
export const register = (caseId: number) => api.get<T.Register>(`/cases/${caseId}/register`);
export const retally = (caseId: number) => api.post<{ job_id: number }>(`/cases/${caseId}/retally`);
/** The seizure item check by rules R1-R9 (D-44): the whole case (seizureId null) or one seizure memo. */
export const startSeizureCheck = (caseId: number, seizureId: number | null, method: T.CheckMethod) =>
  api.post<{ run_id: number; job_id: number; articles: number }>(`/cases/${caseId}/seizure-check`, { seizure_id: seizureId, method });
export const seizureCheck = (caseId: number) => api.get<T.SeizureCheckReport>(`/cases/${caseId}/seizure-check`);
export const seizureCheckEstimate = (caseId: number, seizureId: number | null, method: T.CheckMethod) =>
  api.get<T.CheckEstimate>(`/cases/${caseId}/seizure-check/estimate?method=${method}${seizureId == null ? "" : `&seizure_id=${seizureId}`}`);
/** The main and supplementary charge sheets of one FIR merged (D-47). Reads only. */
export const masterTable = (caseId: number, part: T.MasterPart, firId: number | null) =>
  api.get<T.MasterTable>(`/cases/${caseId}/master/${part}${firId == null ? "" : `?fir_id=${firId}`}`);
export const exportMaster = (caseId: number, fmt: "pdf" | "csv", body: { part: T.MasterPart; fir_id: number | null; keys: string[]; selection: string }) =>
  downloadPost(`/cases/${caseId}/export/master.${fmt}`, body);
export const nearMisses = (caseId: number) => api.get<T.NearMisses>(`/cases/${caseId}/near-misses`);
export const decideNearMiss = (caseId: number, d: { check_id: number; index: number; accept: boolean; note: string | null }) =>
  api.post<{ check_id: number; index: number; result: string }>(`/cases/${caseId}/near-misses/decide`, d);
export const confirmMatch = (tallyId: number, handover_item_id: number | null) =>
  api.post<unknown>(`/tally/${tallyId}/confirm`, { handover_item_id });
export const rejectMatch = (tallyId: number, handover_item_id: number | null, note: string | null) =>
  api.post<unknown>(`/tally/${tallyId}/reject`, { handover_item_id, note });
export const setPartial = (tallyId: number, missing_pages: string) => api.post<unknown>(`/tally/${tallyId}/partial`, { missing_pages });
export const people = (caseId: number) => api.get<T.People>(`/cases/${caseId}/people`);
export const decidePeople = (caseId: number, body: { suggestion_id: number; decision: "same_person" | "different_people" }) =>
  api.post<unknown>(`/cases/${caseId}/people/decision`, body);
/** A person of the office corrects how a person's name is spelt (D-42); the papers' words stay as written. */
export const choosePersonName = (caseId: number, personId: number, body: { name: string; reason?: string | null }) =>
  api.post<{ person_id: number; name: string; changed: boolean }>(`/cases/${caseId}/people/${personId}/name`, body);
export const entities = (caseId: number) => api.get<T.Entities>(`/cases/${caseId}/entities`);
export const decideEntities = (caseId: number, body: { suggestion_id: number; decision: "same_entity" | "different_entities" }) =>
  api.post<unknown>(`/cases/${caseId}/entities/decision`, body);
export const conflicts = (caseId: number) => api.get<T.Conflicts>(`/cases/${caseId}/conflicts`);
export const decideConflict = (caseId: number, body: { side: "seized" | "supplied"; id_kind: string; value_norm: string; decision: string; note: string | null }) =>
  api.post<unknown>(`/cases/${caseId}/conflicts/decision`, body);
export const exportNotSupplied = (caseId: number, fmt: "docx" | "pdf") => download(`/cases/${caseId}/export/not-supplied.${fmt}`);
/** The articles selected on the tally screen, as PDF or CSV (8 December 2026). */
export const exportTally = (caseId: number, fmt: "pdf" | "csv", ids: number[], selection: string) =>
  downloadPost(`/cases/${caseId}/export/tally.${fmt}`, { seized_item_ids: ids, selection });

// every value read once more by the model (D-55)
export const verifyReport = (caseId: number) => api.get<T.VerifyReport>(`/cases/${caseId}/verify`);
export const verifyEstimate = (caseId: number) => api.get<T.VerifyEstimate>(`/cases/${caseId}/verify/estimate`);
export const startVerify = (caseId: number) => api.post<{ run_id: number }>(`/cases/${caseId}/verify`, { scope: "all" });
export const undoVerification = (id: number) => api.post<{ verification_id: number }>(`/verifications/${id}/undo`, {});

