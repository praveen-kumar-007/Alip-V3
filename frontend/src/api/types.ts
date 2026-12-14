/**
 * Shapes of the API's answers, taken from the route code (backend/app/api/routes_*.py) and checked against
 * the demo server. Numbers that PostgreSQL returns as `numeric` arrive as strings (e.g. score "0.900").
 * A field typed `| null` really can be null: the screens show "not stated" rather than a default.
 */

export type Role = "reader" | "reviewer" | "administrator";

export interface User {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  must_change_password: boolean;
}

export interface Session {
  user: User;
  csrf_token: string | null;
}

export interface AdminUser {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  must_change_password: boolean;
  locked_until: string | null;
  created_at: string;
}

export interface CaseMember {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  added_by: string | null;
  added_at: string;
}

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

export interface AuditRow {
  id: number;
  at: string;
  actor: string;
  actor_role: string | null;
  action: string;
  entity: string | null;
  entity_id: string | null;
  case_id: number | null;
  before: Json;
  after: Json;
  ip: string | null;
  request_id: string | null;
}

export interface AuditPage {
  items: AuditRow[];
  next_before_id: number | null;
}

export interface AuditVerify {
  rows: number;
  intact: boolean;
  broken: number[];
}

export interface CaseListItem {
  id: number;
  label: string;
  court: string | null;
  notes: string | null;
  created_at: string;
  books: number;
  pages: number;
  reports: number;
  open_issues: number;
  created_by: string | null;
  /** FIR numbers of this case as written, joined with ", ". Null until a report has been read. */
  fir_numbers: string | null;
  police_stations: string | null;
  files_finished: number;
  files_processing: number;
  files_failed: number;
  /** When the last job of the case was created. Null when no job has run. */
  last_activity: string | null;
}

/** GET /overview: counts of real rows in the cases this user may open. */
export interface OverviewTotals {
  cases: number;
  files: number;
  pages: number;
  reports: number;
  open_issues: number;
  open_high_issues: number;
  spans_to_confirm: number;
  pages_unlabelled: number;
  boundaries_to_confirm: number;
  probable_matches: number;
  items_not_supplied: number;
  seized_items: number;
}

export interface OverviewJob {
  id: number;
  kind: string;
  status: string;
  stage: string | null;
  case_id: number;
  case_label: string;
  book_id: number | null;
  file_name: string | null;
  created_by: string | null;
  created_at: string;
  finished_at: string | null;
  last_error: string | null;
}

export interface OverviewFile {
  id: number;
  case_id: number;
  case_label: string;
  file_name: string;
  kind: string;
  page_count: number;
  state: string;
  uploaded_at: string;
  spans_unconfirmed: number;
  open_issues: number;
}

export interface OverviewCase {
  id: number;
  label: string;
  court: string | null;
  created_at: string;
  files: number;
  last_activity: string | null;
}

export interface Overview {
  totals: OverviewTotals;
  files_by_state: { state: string; n: number }[];
  jobs_by_status: { status: string; n: number }[];
  issues_by_kind: { kind: string; severity: string; n: number }[];
  recent_jobs: OverviewJob[];
  files_waiting_for_review: OverviewFile[];
  recent_cases: OverviewCase[];
  language_model: { enabled: boolean; model: string | null; calls_last_24h: number };
}

export interface BookSummary {
  id: number;
  kind: "chargesheet" | "supplementary";
  file_name: string;
  sha256: string;
  page_count: number;
  size_bytes: number | null;
  uploaded_at: string;
  uploaded_by: string | null;
  state: string;
  received_on: string | null;
  for_charge_sheet_id: number | null;
  for_report: string | null;
  finished_at: string | null;
  finished_by: string | null;
}

export interface Extent {
  id: number;
  charge_sheet_id: number;
  book_id: number;
  start_page: number;
  end_page: number;
  start_signal: string | null;
  start_evidence_page: number | null;
  start_evidence_text: string | null;
  end_signal: string | null;
  end_evidence_page: number | null;
  end_evidence_text: string | null;
  score: string | null;
  suggested_by: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  file_name: string;
}

export interface NumberVariant {
  id: number;
  charge_sheet_id: number;
  written_form: string;
  page_id: number | null;
  accepted: boolean;
  kind: string;
  normalised: string | null;
  book_id: number | null;
  file_page: number | null;
  evidence_text: string | null;
}

export interface Report {
  id: number;
  fir_id: number;
  label: string;
  report_no: string | null;
  /** The number the court gave the case of this charge sheet (CC 2121/02). Never its own number. */
  court_case_no?: string | null;
  report_date: string | null;
  report_type: string;
  supplements_id: number | null;
  chain_seq: number | null;
  known_from_summary_only: boolean;
  ps_name: string | null;
  district: string | null;
  court: string | null;
  io_name: string | null;
  suggested_by: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  fir_no: string | null;
  supplements_label: string | null;
  extents: Extent[];
  number_variants: NumberVariant[];
}

export interface CaseDetail {
  id: number;
  label: string;
  court: string | null;
  notes: string | null;
  created_at: string;
  created_by: string | null;
  books: BookSummary[];
  reports: Report[];
}

export interface Check {
  check: string;
  rows_found: number;
  core: boolean;
  meaning: string;
}

export interface CheckSummary {
  checks: Check[];
  clean: boolean;
}

export interface Coverage {
  book_id: number;
  file_name: string;
  pages_in_book: number;
  page_rows: number;
  pages_covered: number;
  pages_in_x99: number;
  pages_in_two_spans: number;
  span_count: number;
  pages_confirmed: number;
  spans_unconfirmed: number;
  /** D-31: what a check found something against, and what was accepted because nothing was. */
  pages_needing_person?: number;
  spans_needing_person?: number;
  spans_accepted_automatically?: number;
  issues_needing_person?: number;
  state: string;
  kind: string;
  finished_at: string | null;
  finished_by: string | null;
  reports_in_book: number;
  status_rows_missing: number;
  balanced: boolean;
  not_finished_because: string[];
}

export interface CoverageWithPages extends Coverage {
  pages: { without_span: number[]; x99: number[]; not_confirmed: number[]; needs_person?: number[] };
}

export interface OffsetRun {
  book_id: number;
  page_offset: number | null;
  from_file_page: number;
  to_file_page: number;
  from_printed: number | null;
  to_printed: number | null;
  pages: number;
}

export interface IndexRow {
  id: number;
  book_id: number;
  serial_no: string | null;
  particulars: string | null;
  printed_page: number | null;
  file_page: number | null;
  anomaly: string | null;
  charge_sheet_id: number | null;
  index_file_page: number | null;
  row_text: string | null;
  printed_page_raw: string | null;
  resolved_by: string | null;
  suggested_by: string | null;
  confirmed_by: string | null;
}

export interface ReconItem {
  seizure_id: number;
  seized_item_id: number;
  item_no: string | null;
  written_in_list: string;
  listed_book_id: number | null;
  listed_page: number | null;
  /** The file the memo line is in: with listed_page, the proof of the article. */
  listed_file?: string | null;
  kind_name?: string | null;
  listed_copy_kind?: string | null;
  supply_position: string;
  where_found: string;
  position: string;
  tally_id?: number | null;
  tally_status?: string | null;
  matched_on: string | null;
  confirmed_by: string | null;
  refs: RegisterRef[];
}

export interface ReconMemo {
  seizure_id: number;
  memo_no: string;
  memo_type: string | null;
  memo_date: string | null;
  memo_date_as_written?: string | null;
  place?: string | null;
  seized_from_as_written?: string | null;
  /** The words of the memo's heading as they stand on its first page. */
  evidence_text?: string | null;
  pages_note?: string | null;
  read_in_parts?: { place: string | null; source_person: string | null; memo_date: string | null } | null;
  book_id: number | null;
  file_name: string | null;
  start_page: number | null;
  end_page: number | null;
  listed: number;
  in_charge_sheet: number;
  supplied_later: number;
  partly: number;
  probable: number;
  not_supplied: number;
  items: ReconItem[];
}

export interface Reconciliation {
  memos: ReconMemo[];
  totals: { listed: number; in_charge_sheet: number; supplied_later: number; partly: number; probable: number; not_supplied: number };
  handovers: { id: number; book_id: number; file_name: string; received_on: string | null; for_report: string | null; items: number; physical_objects: number; not_in_any_seizure_list: number }[];
  documents_in_charge_sheet: number;
  m33: { report: string; status: string; note: string | null; suggested_by: string | null; confirmed_by: string | null }[];
  note: string;
}

/** One place a paper is listed: the memo, the article, and the page of the memo line. */
export interface PaperListing {
  seized_item_id: number;
  tally_id: number;
  memo_no: string;
  memo_type: string | null;
  item_no: string | null;
  written: string;
  memo_book_id: number | null;
  memo_page: number | null;
  memo_file: string | null;
  result: string | null;
  matched_on: string | null;
  similarity: number | string | null;
  confirmed_by: string | null;
}

/** A paper filed in the charge sheet (M28, M12, M13) or handed over later (M33), and the seizure memo that lists it. */
export interface PaperRow {
  id: number;
  description: string;
  kind_name: string;
  copy_kind: string | null;
  book_id: number | null;
  file_name: string | null;
  page_start: number | null;
  page_end: number | null;
  part_code: string | null;
  handed_over_later: boolean;
  received_on: string | null;
  position: string;
  listed_in: PaperListing[];
}

export interface PapersVsSeizure {
  documents: PaperRow[];
  totals: { papers: number; in_a_seizure_memo: number; likely: number; in_no_seizure_memo: number };
  note: string;
}

/** A row of the charge sheet's index with the columns of an index drawn as a table. */
export interface CaseIndexRow extends IndexRow {
  /** The index tally: was the paper found among the uploaded files, where, and on what ground. */
  found_result?: "FOUND" | "PROBABLE" | "NOT_FOUND" | null;
  found_book_id?: number | null;
  found_page?: number | null;
  found_page_end?: number | null;
  found_how?: string | null;
  found_file_name?: string | null;
  file_name: string;
  printed_page_to: number | null;
  pages_stated: number | null;
  doc_date_as_written: string | null;
}

export interface CaseIndex {
  items: CaseIndexRow[];
  found?: number;
  probable?: number;
  not_found?: number;
  not_yet_looked_for?: number;
  rows: number;
  pages_listed: number;
  last_page_listed: number | null;
  serials_absent: number[];
}

export interface JobSummary {
  id: number;
  kind: string;
  book_id?: number | null;
  file_name?: string | null;
  status: string;
  stage: string | null;
  attempts: number;
  last_error: string | null;
  created_by?: string | null;
  created_at: string;
  finished_at: string | null;
  payload: Json;
  progress?: Json;
}

export interface JobEvent {
  at: string;
  stage: string | null;
  level: string;
  message: string | null;
  stats: { [key: string]: Json } | null;
}

export interface JobDetail extends JobSummary {
  case_id: number;
  max_attempts: number;
  events: JobEvent[];
}

export interface BookDetail {
  id: number;
  case_id: number;
  kind: "chargesheet" | "supplementary";
  file_name: string;
  sha256: string;
  page_count: number;
  uploaded_at: string;
  uploaded_by: string | null;
  received_on: string | null;
  for_charge_sheet_id: number | null;
  size_bytes: number | null;
  state: string;
  finished_at: string | null;
  finished_by: string | null;
  notes: string | null;
  coverage: Coverage;
  offset_runs: OffsetRun[];
  index: IndexRow[];
  jobs: JobSummary[];
}

/** A list the server may cut: `count` is its true length, `shown` the part sent. */
export interface CutList<T> {
  count: number;
  shown: T[];
  cut_at: number | null;
}

export interface PaperNotCovered {
  span_id: number;
  code: string;
  part: string;
  pages: string;
  first_page: number;
  why?: string;
}

export interface CompletenessFile {
  book_id: number;
  file_name: string;
  kind: string;
  state: string;
  pages: { in_file: number; rows: number; with_text: number; blank: number; exact_copies: number; labelled: number };
  labels: { total: number; confirmed: number; auto: number; needs_person: number; by_part: Record<string, number> };
  papers: { of_parts_that_are_read: number; exact_copies_not_read_twice: number; with_values: number; values_taken: number };
  language_model: { on: boolean; papers_read: number };
  not_covered: { pages_without_text: CutList<number>; pages_without_label: CutList<number>; papers_nothing_read: CutList<PaperNotCovered>; model_not_done: CutList<PaperNotCovered> };
}

/** What was read, labelled and taken from every file of a case, and the exact list of what was not. */
export interface Completeness {
  case_id: number;
  complete: boolean;
  not_complete_because: string[];
  totals: { files: number; pages: number; pages_with_text: number; pages_labelled: number; labels: number; labels_accepted_automatically: number; labels_confirmed: number; papers_read: number; values_taken: number; seizure_memos: number; seized_articles: number };
  files: CompletenessFile[];
  police_index: { lines?: number; found?: number; probable?: number; not_located: CutList<{ serial_no: string; particulars: string; from_sheet: number | null; to_sheet: number | null }> };
  seizure: { memos: number; articles: number; memos_without_articles: CutList<{ memo_no: string; book_id: number | null; start_page: number | null }>; tally: { found: number; likely: number; not_found: number } };
  waiting_for_a_person: { labels: CutList<unknown>; issues: CutList<unknown> };
  jobs_not_finished: { id: number; kind: string; book_id: number | null; status: string; stage: string | null; last_error: string }[];
  stages_that_did_not_start: { job_id: number; stage: string; message: string }[];
  language_model_on: boolean;
}

/** The state of a label (D-31): confirmed by a person; accepted automatically because no check found anything against
 *  it; or waiting for a person because a check did, with the reasons. */
export type ReviewState = "confirmed" | "auto" | "needs_person";

export interface PageSpanChip {
  span_id: number;
  code: string;
  region: string;
  confirmed: boolean;
  review_state?: ReviewState;
  review_reasons?: string[] | null;
  charge_sheet_id: number | null;
}

export interface PageRow {
  id: number;
  file_page: number;
  printed_page: number | null;
  page_offset: number | null;
  typed_part_no: number | string | null;
  part_page: number | null;
  printed_page_confidence: string | null;
  printed_page_source: string | null;
  is_blank: boolean;
  has_text_layer: boolean;
  /** The page's words are the file's own visible text: read exactly, not by OCR. Absent on an older server. */
  typed_text?: boolean;
  width_px: number | null;
  height_px: number | null;
  has_image: boolean;
  readings: number;
  open_disagreements: number;
  open_issues: number;
  spans: PageSpanChip[] | null;
  duplicate_of: { original_book_id: number; original_file_page: number; kind: string; similarity: string | number | null }[] | null;
}

export interface Reading {
  engine: string;
  text: string | null;
  avg_confidence: string | null;
  engine_version: string | null;
  lang: string | null;
  word_count: number | null;
  low_conf_words: number | null;
}

export interface Disagreement {
  id: number;
  page_id: number;
  word_box: string | null;
  reading_1: string;
  reading_2: string;
  is_digit: boolean;
  issue_id: number | null;
  engine_1: string | null;
  engine_2: string | null;
  chosen_reading: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  issue_status?: string | null;
}

export interface PageOcr {
  page: {
    id: number;
    book_id: number;
    file_page: number;
    printed_page: number | null;
    page_offset: number | null;
    typed_part_no: number | string | null;
    part_page: number | null;
  };
  readings: Reading[];
  disagreements: Disagreement[];
}

export interface SegmentCode {
  code: string;
  family: string;
  side: string;
  name: string;
  part_nos: number[] | null;
  is_required: boolean;
  in_form_column: boolean;
}

export interface StatusValue {
  status: string;
  needs_span: string;
  needs_other_cs: boolean;
}

export interface SegmentCodes {
  codes: SegmentCode[];
  statuses: StatusValue[];
}

export interface Span {
  id: number;
  charge_sheet_id: number | null;
  book_id: number;
  code: string;
  start_page: number;
  end_page: number;
  region: string;
  parent_span_id: number | null;
  suggested_by: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  review_state?: ReviewState;
  review_reasons?: string[] | null;
  rule_name: string | null;
  evidence_page: number | null;
  evidence_text: string | null;
  score: string | null;
  note: string | null;
  created_at: string;
  code_name: string;
  side: string;
  report_label: string | null;
}

export interface SpanInput {
  code: string;
  start_page: number;
  end_page: number;
  region: string;
  charge_sheet_id: number | null;
  parent_span_id: number | null;
  note: string | null;
  confirm?: boolean;
}

export interface BoardCode {
  code: string;
  name: string;
  part_nos: number[] | null;
  in_form_column: boolean;
}

export interface BoardReport {
  id: number;
  label: string;
  court_case_no?: string | null;
  report_type: string;
  report_date: string | null;
  known_from_summary_only: boolean;
}

export interface BoardCellSpan {
  span_id: number;
  book_id: number;
  start_page: number;
  end_page: number;
  confirmed: boolean;
}

export interface BoardCell {
  charge_sheet_id: number;
  code: string;
  status: string;
  other_charge_sheet_id: number | null;
  other_label: string | null;
  note: string | null;
  suggested_by: string | null;
  confirmed_by: string | null;
  spans: BoardCellSpan[] | null;
}

export interface StatusBoard {
  codes: BoardCode[];
  reports: BoardReport[];
  cells: BoardCell[];
  counts: Record<string, number>;
  expected_cells: number;
  decided_cells: number;
  to_be_decided: number;
}

export interface Issue {
  id: number;
  kind: string;
  severity: string;
  status: string;
  description: string;
  details: Json;
  book_id: number | null;
  file_name: string | null;
  page_id: number | null;
  file_page: number | null;
  span_id: number | null;
  charge_sheet_id: number | null;
  created_at: string;
  created_by: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  disagreement_id: number | null;
  /** D-31: true where the machine may be wrong (a conflict, a mismatch, a failed step); false for a finding about the papers. */
  needs_person?: boolean;
  policy_why?: string | null;
}

export interface IssueList {
  items: Issue[];
  open_by_kind: { kind: string; n: number; needs_person?: boolean }[];
  needing_person?: number;
}

export interface FactField {
  name: string;
  type: string;
  nullable: boolean;
}

export interface FactTable {
  table: string;
  part: string;
  fields: FactField[];
}

export interface FactCount {
  table: string;
  part: string;
  rows_total: number;
  rows_confirmed: number;
}

/** A row of an extraction table: the proof columns are fixed, the rest depend on the table. */
export interface FactRow {
  id: number;
  span_id: number | null;
  book_id: number | null;
  page_ref: number | null;
  region: string | null;
  value_as_written: string | null;
  value_normalised: string | null;
  confidence: string | null;
  created_by: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  superseded_by: number | null;
  file_name: string | null;
  report_label: string | null;
  /** For each column naming a person, place, bank, court, office or company: the corrected name of what it names (D-37).
   * The column itself keeps the words as written. Absent on an older server. */
  canonical_names?: Record<string, string>;
  [field: string]: Json | undefined;
}

export interface HeaderSource {
  id: number;
  entity: string;
  entity_id: number;
  field: string;
  span_id: number | null;
  book_id: number | null;
  page_ref: number | null;
  value_as_written: string | null;
  value_normalised: string | null;
  confidence: string | null;
  created_by: string | null;
  confirmed_by: string | null;
  file_name: string | null;
}

export interface Identifier {
  kind: string;
  as_written: string | null;
  normalised: string | null;
}

export interface Physical {
  object_type: string | null;
  label_text: string | null;
  make: string | null;
  capacity: string | null;
  serial_no: string | null;
  seal_or_memo_no: string | null;
  colour: string | null;
  condition: string | null;
}

export interface SeizedItem {
  id: number;
  /** What the line states about itself, read by fixed rules: only what is written. Absent on an older server. */
  details?: {
    bank?: string;
    period_as_written?: string;
    period_from?: string;
    period_to?: string;
    pages?: number;
    pages_as_written?: string;
    /** The heading of the list the article stands in, when a memo lists each person's articles apart, each from 1. */
    list_heading?: string;
  } | null;
  /** Set on a paper that lies INSIDE another article (a file and its contents): the article it belongs to. */
  parent_item_id?: number | null;
  seizure_id: number;
  item_no_as_written: string;
  description: string;
  item_kind: string;
  kind_name: string;
  copy_kind: string;
  copy_kind_evidence: string | null;
  quantity: string | null;
  item_date: string | null;
  amount: string | null;
  pages_stated: string | null;
  book_id: number | null;
  page_ref: number | null;
  span_id: number | null;
  is_not_specified: boolean;
  created_by: string | null;
  confirmed_by: string | null;
  identifiers: Identifier[] | null;
  physical: Physical | null;
}

export interface SeizureMemo {
  id: number;
  memo_no: string;
  memo_date: string | null;
  memo_date_as_written: string | null;
  place: string | null;
  by_other_agency: string | null;
  seized_from_as_written: string | null;
  io_name: string | null;
  source_code: string | null;
  book_id: number | null;
  page_ref: number | null;
  evidence_text: string | null;
  created_by: string | null;
  confirmed_by: string | null;
  file_name: string | null;
  /** As the memo's heading words it: "Seizure Memo", "Office Search Panchnama". Absent until the memo-wise reader has run. */
  memo_type?: string | null;
  /** Pages that stand apart and were joined to this memo because their articles carry on its numbering. */
  pages_note?: string | null;
  /** The pages of the memo's paper. Absent on an older server. */
  start_page?: number | null;
  end_page?: number | null;
  /** What the Panchnamas part read from the same paper: used where the memo's own number was not read. */
  read_in_parts?: {
    memo_no: string | null;
    place: string | null;
    source_person: string | null;
    memo_date: string | null;
    memo_date_time_as_written: string | null;
    created_by: string | null;
    page_ref: number | null;
  } | null;
  items: SeizedItem[];
  reports: { seizure_id: number; relation: string; label: string }[];
  /** The corrected place and person of the memo (D-37), by column; the columns keep the words as written. */
  canonical?: Record<string, string>;
}

export interface SuppliedItem {
  id: number;
  item_kind: string;
  kind_name: string;
  copy_kind: string;
  copy_kind_evidence: string | null;
  description: string | null;
  pages: string | null;
  book_id: number | null;
  file_name: string | null;
  page_start: number | null;
  page_end: number | null;
  mode: string;
  handed_on: string | null;
  received_on: string | null;
  identifiers: Identifier[] | null;
  unlisted: boolean;
}

export interface RegisterRef {
  /** The file the page is in: two files of one case can both have a page 207. Absent on an older server. */
  file_name?: string | null;
  handover_item_id: number;
  place: string;
  book_id: number | null;
  page_start: number | null;
  page_end: number | null;
  pages: string | null;
  copy_kind: string | null;
  received_on: string | null;
  description: string | null;
  pass_no: number | null;
  similarity: string | number | null;
  matched_on: string | null;
  result: string | null;
}

export interface RegisterItem {
  case_id: number;
  seizure_id: number;
  memo_no: string;
  memo_date: string | null;
  by_other_agency: string | null;
  seized_item_id: number;
  item_no: string;
  item_kind: string;
  listed_copy_kind: string;
  written_in_list: string;
  quantity: string | null;
  amount: string | null;
  pages_stated: string | null;
  listed_book_id: number | null;
  listed_page: number | null;
  is_not_specified: boolean;
  tally_id: number | null;
  tally_status: string | null;
  pass_no: number | null;
  similarity: string | number | null;
  missing_pages: string | null;
  confirmed_by: string | null;
  matched_on: string | null;
  seized_text: string | null;
  supplied_text: string | null;
  supply_position: string;
  where_found: string;
  refs: RegisterRef[];
  listed_file: string | null;
}

export interface RegisterSummaryRow {
  seizure_id: number;
  memo_no: string;
  memo_date: string | null;
  listed: number;
  supplied: number;
  partly: number;
  probable: number;
  not_supplied: number;
  not_yet_tallied: number;
}

/* ---- the seizure item check by rules R1-R9 (D-44) ---- */
export type CheckPosition = "FOUND" | "MENTION_ONLY" | "NOT_FOUND" | "NEEDS_PERSON" | "NOT_CHECKED";

export interface CheckPlace {
  book_id: number;
  page: number;
  last_page?: number;
  file_name: string | null;
  place: string | null;
  quote: string;
  date_as_written?: string;
  matched_fields?: string[];
  verified?: string;
  reason?: string;
  what?: string;
  form?: string | null;
  decision?: { result: "accepted" | "set_aside"; by: string; note: string | null; at?: string } | null;
}

export interface CheckItem {
  seized_item_id: number;
  seizure_id: number;
  memo_no: string;
  memo_date: string | null;
  memo_date_as_written: string | null;
  item_no: string;
  item_kind: string;
  description: string;
  amount_as_written: string | null;
  item_date_as_written: string | null;
  listed_book_id: number | null;
  listed_page: number | null;
  listed_file: string | null;
  tally_status: string | null;
  position: CheckPosition;
  found_by: string | null;
  mark: string | null;
  check_id: number | null;
  run_id: number | null;
  check_status: CheckPosition | null;
  documents: CheckPlace[] | null;
  mentions: CheckPlace[] | null;
  near_misses: CheckPlace[] | null;
  matched_on: string | null;
  undated: boolean | null;
  memo_date_not_stated: boolean | null;
  ocr_uncertain: boolean | null;
  reason: string | null;
  checked_at: string | null;
  model: string | null;
  pages_read: number | null;
  scans_opened: string[] | null;
  looked_for: Record<string, unknown> | null;
  times_checked: number;
  history: { run_id: number; status: CheckPosition; at: string }[];
  method: CheckMethod | "rules_search";
  pages_read_in_full: number | null;
  parts: number | null;
  pages_gathered?: number | null;
  pages_given?: number | null;
  pages_in_case?: number | null;
  papers_asked_for?: number | null;
}

/** gathered (D-46): ALIP gathers the pages by loose rules, Claude reads five articles at a time and decides.
 *  full_read (D-45): Claude reads every page of the case. */
export type CheckMethod = "gathered" | "full_read";

export interface CheckEstimate {
  method: CheckMethod;
  memos: number;
  articles: number;
  articles_per_reading: number;
  readings: number;
  case_tokens: number;
  usd_low: number;
  usd_high: number;
  parts?: number;
  minutes_per_reading?: string;
  pages_per_article?: number;
  pages_in_case?: number;
}

// ---------------------------------------------------------------- merged charge sheets (D-47)
export type MasterPart = "accused" | "witness" | "section" | "document" | "police_list" | "seizure" | "paper";

export interface MasterSheet {
  charge_sheet_id: number;
  label: string;
  court_case_no?: string | null;
  report_no: string | null;
  report_type: string;
  type_word: string;
  report_date: string | null;
  ord: number;
  counts: boolean;
  known_from_summary_only: boolean;
  rows: Partial<Record<MasterPart, number>>;
}

export interface MasterFir {
  fir_id: number;
  fir_no: string;
  charge_sheets: MasterSheet[];
  sheets_counted: number;
  single: boolean;
}

export interface MasterAppearance {
  charge_sheet_id: number;
  label: string;
  report_no: string | null;
  report_type: string;
  report_date: string | null;
  ord: number;
  no_in_sheet: string | null;
  name_as_written: string | null;
  row_id: number;
  book_id: number | null;
  file_name: string | null;
  page: number | null;
  printed_page: string | null;
  value_as_written: string | null;
  confirmed_by: string | null;
  fields: Record<string, Json>;
}

export interface MasterLine {
  merge_key: string;
  person_id: number | null;
  name: string;
  named_in: number;
  sheets_in_fir: number;
  first_ord: number;
  last_ord: number;
  fields: Record<string, Json>;
  differing_fields: string[];
  appearances: MasterAppearance[];
  changes: string[];
  not_linked: boolean;
}

export interface MasterTable {
  part: MasterPart;
  title: string;
  fields: { name: string; label: string }[];
  firs: MasterFir[];
  fir_id: number | null;
  lines: MasterLine[];
  parts: { part: MasterPart; title: string }[];
}

export interface CheckMemo {
  seizure_id: number;
  memo_no: string;
  memo_date: string | null;
  items: number;
  found: number;
  mention_only: number;
  not_found: number;
  needs_person: number;
  not_checked: number;
  percent_found: number;
  missing: string[];
  to_check: number;
  times_checked: number;
  last_checked_at: string | null;
}

export interface CheckRun {
  id: number;
  seizure_id: number | null;
  memo_no: string | null;
  status: "queued" | "running" | "done" | "failed";
  method: CheckMethod | "rules_search";
  items: number;
  model: string | null;
  effort: string | null;
  stats: Record<string, unknown>;
  started_by: string;
  created_at: string;
  finished_at: string | null;
  job_id: number | null;
}

export interface CheckShort {
  seized_item_id: number;
  memo_no: string;
  item_no: string;
  description: string;
}

export interface SeizureCheckReport {
  items: CheckItem[];
  memos: CheckMemo[];
  totals: { items: number; found: number; mention_only: number; not_found: number; needs_person: number; not_checked: number; percent_found: number; checks_run: number };
  found_without_date: (CheckShort & { documents: CheckPlace[]; memo_date_not_stated: boolean })[];
  multiple_documents: (CheckShort & { documents: CheckPlace[] })[];
  date_near_misses: (CheckShort & { near_miss: CheckPlace })[];
  next_steps: { request_from_court: CheckShort[]; scans_to_check: (CheckShort & { reason: string | null })[] };
  runs: CheckRun[];
  running: CheckRun | null;
  can_run: boolean;
  to_check: number;
  model: string;
  effort: string;
  rules: string;
  method: CheckMethod | "rules_search";
  estimate: CheckEstimate | null;
}

export interface NearMiss {
  check_id: number;
  check_status: CheckPosition;
  checked_at: string;
  idx: number;
  seized_item_id: number;
  item_no: string;
  description: string;
  item_kind: string;
  item_date_as_written: string | null;
  amount_as_written: string | null;
  listed_book_id: number | null;
  listed_page: number | null;
  seizure_id: number;
  memo_no: string;
  memo_date_as_written: string | null;
  tally_status: string | null;
  tally_confirmed_by: string | null;
  book_id: number;
  page: number;
  last_page: number | null;
  file_name: string | null;
  place: string | null;
  quote: string | null;
  date_as_written: string | null;
  reason: string | null;
  decision: { result: "accepted" | "set_aside"; by: string; note: string | null; at?: string } | null;
}

export interface NearMisses {
  near_misses: NearMiss[];
  totals: { near_misses: number; articles: number; to_decide: number; articles_to_decide: number; accepted: number; set_aside: number };
}

export interface Register {
  items: RegisterItem[];
  summary: RegisterSummaryRow[];
  supplied_not_listed: {
    id: number;
    item_kind: string;
    description: string | null;
    pages: string | null;
    book_id: number | null;
    file_name: string | null;
    page_start: number | null;
    copy_kind: string | null;
  }[];
  retally_queue: { seized_item_id: number; memo_no: string; item_no_as_written: string; status: string }[];
  note: string;
}

export interface ConflictArticle {
  id_kind: string;
  value_norm: string;
  value_as_written: string | null;
  seized_item_id: number;
  memo_no: string;
  item_no: string;
  copy_kind: string;
  description: string | null;
  book_id: number | null;
  page_ref: number | null;
  file_name: string | null;
}

export interface Conflict {
  case_id: number;
  id_kind: string;
  value_norm: string;
  articles: number;
  severity: string;
  where_it_appears: string | null;
  decision_recorded: string | null;
  decided_by: string | null;
  decision_note: string | null;
  articles_detail?: ConflictArticle[];
}

/** One way the papers write a person's name, with where (D-35). */
export interface PersonVariant {
  person_id: number;
  written_name: string;
  book_id: number;
  page_ref: number;
  role_hint: string | null;
  file_name: string | null;
}

export interface Person {
  id: number;
  canonical_name: string;
  /** Why the machine joined the other spellings to this person. */
  notes: string | null;
  created_by: string | null;
  variants: PersonVariant[];
  roles: string[];
  spellings: string[];
}

export interface PeopleSuggestion {
  id: number;
  person_a: number;
  name_a: string;
  person_b: number;
  name_b: string;
  reason: string;
  decision: string | null;
}

export interface People {
  people: Person[];
  may_be_same: PeopleSuggestion[];
  decided: { name_a: string; name_b: string; decision: string; decided_by: string; decided_at: string }[];
}

export interface EntityVariant {
  entity_id: number;
  written_name: string;
  tbl: string;
  row_id: number;
  col: string;
  book_id: number | null;
  page_ref: number | null;
  file_name: string | null;
}

/** A place, police station, court, bank, bank branch, office or company of the case (D-37). */
export interface CaseEntity {
  id: number;
  kind: string;
  canonical_name: string;
  /** Why the machine joined the other spellings. */
  notes: string | null;
  created_by: string | null;
  variants: EntityVariant[];
  spellings: string[];
}

export interface EntitySuggestion {
  id: number;
  kind: string;
  entity_a: number;
  name_a: string;
  entity_b: number;
  name_b: string;
  reason: string;
}

export interface Entities {
  entities: CaseEntity[];
  may_be_same: EntitySuggestion[];
  decided: { kind: string; name_a: string; name_b: string; decision: string; decided_by: string; decided_at: string }[];
  conflicts: { id: number; description: string; status: string }[];
}

export interface Conflicts {
  seized: Conflict[];
  supplied: Conflict[];
  decisions: string[];
  severity_rule: Record<string, string>;
}

export interface ScoreParts {
  dense?: { rank: number; score: number };
  keyword?: { rank: number; score: number };
  exact?: { matched: string[] };
}

export interface SearchHit {
  chunk_id: string;
  book_id: number;
  page_start: number | null;
  page_end: number | null;
  text: string;
  header: string | null;
  segment_code: string | null;
  segment_name: string | null;
  charge_sheet_id: number | null;
  report_label: string | null;
  ocr_engine: string | null;
  ocr_confidence: string | null;
  ocr_uncertain: boolean | null;
  file_name: string;
  book_kind: string;
  score: number;
  score_parts: ScoreParts;
  citation: string;
}

export interface SearchResult {
  question: string;
  mode: string;
  embedder: string;
  semantic: boolean;
  hits: SearchHit[];
  searched: { keyword_terms: string[]; exact_terms: string[]; filters: Record<string, Json> };
}

export interface LawSection {
  id: number;
  act: string;
  section: string;
  title: string | null;
  new_act: string | null;
  new_section: string | null;
  alip_parts: number[] | null;
  verified: boolean;
  verified_by: string | null;
  verified_at: string | null;
  source: string | null;
}

export interface LawNotFound {
  id: number;
  act: string;
  section: string;
  case_id: number | null;
  book_id: number | null;
  page_ref: number | null;
  first_seen_at: string;
}

export interface Law {
  sections: LawSection[];
  not_found: LawNotFound[];
  note: string;
}

export interface VerifyFile {
  book_id: number;
  sha256: string;
  file_present: boolean;
  unchanged: boolean;
}

export interface UploadedBook {
  id?: number;
  book_id?: number;
  job_id?: number;
  [key: string]: Json | undefined;
}

/** A charge sheet a file holds, from page to page, said by a person (D-48). */
export interface SaidSheet {
  name: string;
  kind: "original" | "supplementary" | "further";
  report_date: string | null;
  fir_no: string | null;
  start_page: number | null;
  end_page: number | null;
}

/** One stage of a job, as GET /processing lists it. `weight` is the stage's share of the whole job. */
export interface ProcessingStage {
  name: string;
  label: string;
  status: "done" | "warn" | "running" | "waiting" | "failed" | "blocked";
  seconds: number | null;
  message: string | null;
  weight: number;
}

/** A job with how far it has got. `stage_done` / `stage_total` are null when the stage does not count its work. */
export interface ProcessingJob {
  id: number;
  kind: string;
  status: string;
  case_id: number;
  case_label: string;
  book_id: number | null;
  file_name: string | null;
  book_kind: string | null;
  page_count: number | null;
  phase: number | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  heartbeat_at: string | null;
  heartbeat_age_seconds: number | null;
  /** Running, but the worker has not reported for over 2 minutes. */
  stalled: boolean;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  /** 1 = next. Only for a queued job. */
  queue_position: number | null;
  /** 0 to 100 for the whole job, stages weighted by their usual cost. */
  percent: number;
  stage: string | null;
  stage_label: string | null;
  stage_done: number | null;
  stage_total: number | null;
  stage_unit: string | null;
  stage_percent: number | null;
  stage_started_at: string | null;
  stage_elapsed_seconds: number | null;
  /** For the rest of the current stage only. */
  eta_seconds: number | null;
  stages: ProcessingStage[];
}

export interface Processing {
  now: string;
  summary: { running: number; queued: number; waiting_review: number; failed: number; done_last_24h: number };
  jobs: ProcessingJob[];
}

// ---------------------------------------------------------------- every value read once more (D-55)
export interface VerifyRun {
  id: number;
  scope: "new" | "all";
  status: "queued" | "running" | "done" | "failed";
  stats: Record<string, number | string>;
  started_by: string;
  created_at: string;
  finished_at: string | null;
  model: string | null;
}

export interface VerifyChange {
  id: number;
  run_id: number;
  table_name: string;
  row_id: number;
  verdict: "fixed" | "duplicate" | "wrong" | "refused";
  reason: string | null;
  duplicate_of: number | null;
  before: Record<string, Json> | null;
  after: Record<string, Json> | null;
  proof: { field: string; page: number; quote: string }[];
  page: number | null;
  book_id: number | null;
  as_written: string | null;
  undone_by: string | null;
  undone_at: string | null;
  created_at: string;
}

export interface VerifyReport {
  runs: VerifyRun[];
  changes: VerifyChange[];
  totals: Partial<Record<"correct" | "fixed" | "duplicate" | "wrong" | "refused", number>>;
}

export interface VerifyEstimate {
  values: number;
  readings: number;
  values_per_reading: number;
  usd_low: number;
  usd_high: number;
  model: string;
  effort: string;
}

