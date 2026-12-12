import { useQuery } from "@tanstack/react-query";
import * as ep from "../api/endpoints";
import type { CaseIndexRow } from "../api/types";
import { DataTable, type Column } from "../components/DataTable";
import { Dash, PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { Badge, PageLink, QueryView } from "../components/ui";

/** The charge sheet's own index: its list of documents, row by row as the police wrote it. */
export function IndexListPage() {
  const { caseId } = useCase();
  const index = useQuery({ queryKey: ["case-index", caseId], queryFn: () => ep.caseIndex(caseId) });
  const columns: Column<CaseIndexRow>[] = [
    { id: "serial", header: "Sr. no.", value: (r) => (r.serial_no && /^\d+$/.test(r.serial_no) ? Number(r.serial_no) : r.serial_no), kind: "nowrap", rowHeader: true, cell: (r) => r.serial_no ?? <Dash /> },
    { id: "paper", header: "Description of paper, as written", value: (r) => r.particulars, kind: "wide" },
    { id: "date", header: "Date, as written", value: (r) => r.doc_date_as_written, kind: "nowrap", cell: (r) => r.doc_date_as_written ?? <Dash /> },
    {
      id: "pages",
      header: "Page no. in the charge sheet",
      value: (r) => r.printed_page,
      kind: "nowrap",
      cell: (r) =>
        r.printed_page == null ? <Dash /> : r.printed_page_to != null && r.printed_page_to !== r.printed_page ? `${r.printed_page} to ${r.printed_page_to}` : String(r.printed_page),
    },
    { id: "count", header: "No. of pages", value: (r) => r.pages_stated, align: "right", cell: (r) => r.pages_stated ?? <Dash /> },
    {
      id: "found",
      header: "Found in the uploaded files",
      value: (r) => (r.found_result === "FOUND" ? "found" : r.found_result === "PROBABLE" ? "likely" : r.found_result === "NOT_FOUND" ? "not found" : null),
      kind: "medium",
      cell: (r) =>
        r.found_result == null ? (
          <span className="muted">not looked for yet</span>
        ) : (
          <>
            <Badge tone={r.found_result === "FOUND" ? "ok" : r.found_result === "PROBABLE" ? "warn" : "bad"}>
              {r.found_result === "FOUND" ? "found" : r.found_result === "PROBABLE" ? "likely, to confirm" : "not found"}
            </Badge>{" "}
            {r.found_page != null && <PageLink caseId={caseId} bookId={r.found_book_id ?? null} page={r.found_page} end={r.found_page_end ?? undefined} fileName={r.found_file_name ?? undefined} />}
            {r.found_how && <span className="cell-sub">{r.found_how}</span>}
          </>
        ),
    },
    {
      id: "read",
      header: "Row read on",
      value: (r) => r.index_file_page,
      kind: "nowrap",
      cell: (r) => <PageLink caseId={caseId} bookId={r.book_id} page={r.index_file_page} fileName={r.file_name} />,
    },
  ];
  return (
    <div>
      <PageHeader
        title="Index (list of documents)"
        sub="The index at the start of the charge sheet, row by row as written: every paper the police say they filed, with its date, its page numbers in the charge sheet and how many pages it has. It is shown here as a list of its own and is not used to label the pages. The last column says whether each paper was found among the uploaded files; “not found” often means a volume has not been uploaded yet."
      />
      <QueryView query={index} what="the index">
        {(d) => (
          <>
            {d.rows > 0 && (
              <dl className="facts facts-inline">
                <div>
                  <dt>Papers listed</dt>
                  <dd className="tnum">{d.rows}</dd>
                </div>
                <div>
                  <dt>Pages listed (sum of “No. of pages”)</dt>
                  <dd className="tnum">{d.pages_listed}</dd>
                </div>
                <div>
                  <dt>Last page number listed</dt>
                  <dd className="tnum">{d.last_page_listed ?? "not stated"}</dd>
                </div>
                <div>
                  <dt>Found in the uploaded files</dt>
                  <dd className="tnum">{d.found ?? 0}</dd>
                </div>
                <div>
                  <dt>Likely, to confirm</dt>
                  <dd className="tnum">{d.probable ?? 0}</dd>
                </div>
                <div>
                  <dt>Not found in the uploaded files</dt>
                  <dd className="tnum">{d.not_found ?? 0}</dd>
                </div>
                <div>
                  <dt>Serial numbers absent</dt>
                  <dd>{d.serials_absent.length === 0 ? "none" : d.serials_absent.join(", ")}</dd>
                </div>
              </dl>
            )}
            <DataTable
              rows={d.items}
              columns={columns}
              rowKey={(r) => r.id}
              caption="The index of the charge sheet, as written"
              noun="papers"
              pageSize={0}
              empty="No index was read in the files of this case. A charge sheet without an index is handled the same way; nothing depends on it."
            />
          </>
        )}
      </QueryView>
    </div>
  );
}
