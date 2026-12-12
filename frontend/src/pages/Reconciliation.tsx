import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { PaperRow } from "../api/types";
import { Dash, Kpi, PageHeader, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { Badge, Field, QueryView, type Tone } from "../components/ui";
import { formatDate, pagePath } from "../lib/format";

type Tab = "papers" | "later";
type Show = "all" | "found" | "likely" | "missing";

/** A button that opens one page of a file in a new tab, so that two pages can be put side by side. Its words say which
 *  file and page: this is the proof of the row. */
export function OpenPage({ caseId, bookId, page, end, fileName, label }: { caseId: number; bookId: number | null | undefined; page: number | null | undefined; end?: number | null; fileName?: string | null; label: string }) {
  if (bookId == null || page == null) return <span className="muted">page not recorded</span>;
  const pages = end != null && end !== page ? `pages ${page}–${end}` : `page ${page}`;
  return (
    <span className="open-page">
      <Link className="btn btn-small" to={pagePath(caseId, bookId, page)} target="_blank" rel="noreferrer" aria-label={`${label}, ${pages}`}>
        {label} · {pages}
      </Link>
      {fileName && <span className="cell-sub">{fileName}</span>}
    </span>
  );
}

function paperTone(position: string): Tone {
  return position.startsWith("in no") ? "bad" : position.startsWith("likely") ? "warn" : "ok";
}

function PapersTable({ caseId, papers, show, words }: { caseId: number; papers: PaperRow[]; show: Show; words: string }) {
  const want = (p: PaperRow) => {
    const kind: Show = p.position.startsWith("in no") ? "missing" : p.position.startsWith("likely") ? "likely" : "found";
    return (show === "all" || kind === show) && (!words || p.description.toLowerCase().includes(words));
  };
  const shown = papers.filter(want);
  if (shown.length === 0) return <p className="muted">No paper to show with this choice.</p>;
  return (
    <div className="table-wrap">
      <table className="table" aria-label="Papers in the files and the seizure memo that lists each">
        <thead>
          <tr>
            <th scope="col">Paper, by its first words</th>
            <th scope="col">1. Where the paper is</th>
            <th scope="col">2. Where a seizure memo lists it</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((p) => (
            <tr key={p.id}>
              <th scope="row" className="cell-wide">
                <span className="paper-cell">{p.description}</span>
                <span className="cell-sub">
                  {p.kind_name}
                  {p.part_code ? ` · part ${p.part_code}` : ""}
                  {p.handed_over_later ? " · handed over later by the police" : ""}
                </span>
              </th>
              <td>
                <OpenPage caseId={caseId} bookId={p.book_id} page={p.page_start} end={p.page_end} fileName={p.file_name} label="Open the paper" />
              </td>
              <td>
                {p.listed_in.length === 0 ? (
                  <span className="muted">No seizure memo lists this paper</span>
                ) : (
                  <ul className="plain-list">
                    {p.listed_in.slice(0, 3).map((l) => (
                      <li key={l.seized_item_id}>
                        <strong>
                          {l.memo_type ?? "Seizure memo"} {l.memo_no}, article {l.item_no ?? "not numbered"}
                        </strong>{" "}
                        <OpenPage caseId={caseId} bookId={l.memo_book_id} page={l.memo_page} fileName={l.memo_file} label="Open memo page" />
                        <span className="cell-sub">
                          “{l.written.length > 140 ? `${l.written.slice(0, 140)}…` : l.written}”{l.matched_on ? ` · why: ${l.matched_on}` : ""}
                          {l.confirmed_by ? ` · checked by ${l.confirmed_by}` : ""}
                        </span>
                      </li>
                    ))}
                    {p.listed_in.length > 3 && <li className="muted small">and {p.listed_in.length - 3} more possible articles</li>}
                  </ul>
                )}
              </td>
              <td>
                <Badge tone={paperTone(p.position)}>{p.position.startsWith("in no") ? "In no seizure memo" : p.position.startsWith("likely") ? "Likely — check both pages" : "Listed"}</Badge>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The papers in the files read back to the seizure memos (which memo lists each paper), and the police handovers of
 *  additional documents. The memo-by-memo register that stood here was removed on 2 December 2026 at the user's request:
 *  the Tally and the Seizure list already show every memo and article. Reached from the Tally screen. */
export function ReconciliationPage() {
  const { caseId } = useCase();
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = asked === "later" ? "later" : "papers";
  const [show, setShow] = useState<Show>("all");
  const [text, setText] = useState("");
 const recon = useQuery({ queryKey: ["reconciliation", caseId], queryFn: () => ep.reconciliation(caseId) });
  const papers = useQuery({ queryKey: ["papers-vs-seizure", caseId], queryFn: () => ep.papersVsSeizure(caseId), enabled: tab === "papers" });
  const words = text.trim().toLowerCase();

  const filters = (
    <div className="row">
      <Field label="Show">
        {(id) => (
          <select id={id} value={show} onChange={(e) => setShow(e.target.value as Show)}>
            <option value="all">everything</option>
            <option value="missing">only not found</option>
            <option value="likely">only likely — to check</option>
            <option value="found">only found</option>
          </select>
        )}
      </Field>
      <Field label="Words to look for">{(id) => <input id={id} type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="for example: cheque, pass book" />}</Field>
    </div>
  );

  return (
    <div>
      <PageHeader
        title="Papers and police handovers"
        sub="Each paper in the files and the seizure memo that lists it, and the additional documents the police handed over later. The articles of every memo are on the Tally and Seizure list screens."
      />
      <Tabs<Tab>
        label="Papers and police handovers"
        active={tab}
        onChange={(t) => setParams(t === "papers" ? {} : { tab: t }, { replace: true })}
        tabs={[
          { id: "papers", label: "Papers in the charge sheet → which memo lists them", count: papers.data?.totals.papers },
          { id: "later", label: "Additional documents from the police (M33)", count: recon.data?.handovers.length },
        ]}
      />

      {tab === "papers" && (
        <QueryView query={papers} what="the papers" isEmpty={(d) => d.documents.length === 0} empty="No paper has been read in the files yet.">
          {(d) => (
            <>
              <p className="muted">
                Each paper filed in the charge sheet as documentary evidence (parts M28, M12 and M13), and each paper the police handed over later (M33): is it in a seizure memo, and in which
                one?
              </p>
              <div className="kpis">
                <Kpi label="Papers" value={d.totals.papers} />
                <Kpi label="Listed in a seizure memo" value={d.totals.in_a_seizure_memo} tone="ok" />
                <Kpi label="Likely — to check" value={d.totals.likely} tone={d.totals.likely > 0 ? "warn" : undefined} />
                <Kpi label="In no seizure memo" value={d.totals.in_no_seizure_memo} tone={d.totals.in_no_seizure_memo > 0 ? "bad" : undefined} />
              </div>
              {filters}
              <PapersTable caseId={caseId} papers={d.documents} show={show} words={words} />
            </>
          )}
        </QueryView>
      )}

      {tab === "later" && (
        <QueryView query={recon} what="the additional documents">
          {(d) => (
            <>
              <p className="muted">
                M33 is the police handover of additional documents: papers the seizure memos list that were not in the charge sheet as first given. A CD or pen drive is a physical object; its
                contents are never opened.
              </p>
              {d.handovers.length === 0 ? (
                <p className="notice">
                  No additional documents have been uploaded yet. When the police hand papers over, upload them on the <Link to={`/cases/${caseId}/upload`}>Upload</Link> screen with the button
                  “Upload additional documents handed over by the police (M33)”. This register is then worked out again by itself.
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="table" aria-label="Police handovers of additional documents">
                    <thead>
                      <tr>
                        <th scope="col">Received on</th>
                        <th scope="col">File</th>
                        <th scope="col">For report</th>
                        <th scope="col" className="num">
                          Papers and things
                        </th>
                        <th scope="col" className="num">
                          Physical objects
                        </th>
                        <th scope="col" className="num">
                          In no seizure memo
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.handovers.map((h) => (
                        <tr key={h.id}>
                          <td className="nowrap">{h.received_on ? formatDate(h.received_on) : <Dash />}</td>
                          <td>
                            <OpenPage caseId={caseId} bookId={h.book_id} page={1} fileName={h.file_name} label="Open the file" />
                          </td>
                          <td>{h.for_report ?? <Dash />}</td>
                          <td className="num">{h.items}</td>
                          <td className="num">{h.physical_objects}</td>
                          <td className="num">{h.not_in_any_seizure_list}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {d.m33.map((m) => (
                <p key={m.report} className="small">
                  Status of M33 for {m.report}: <Badge tone={m.status === "PRESENT" ? "ok" : "warn"}>{m.status}</Badge> {m.note}{" "}
                  <span className="muted">({m.confirmed_by ? `confirmed by ${m.confirmed_by}` : "suggested from the tally; not confirmed"})</span>
                </p>
              ))}
            </>
          )}
        </QueryView>
      )}
    </div>
  );
}
