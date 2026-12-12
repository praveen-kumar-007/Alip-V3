import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { CompletenessFile, CutList } from "../api/types";
import { Kpi, PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { Badge, Empty, QueryView, Section } from "../components/ui";
import { pagePath } from "../lib/format";

/** A list the server may have cut: its true length is always said. */
function Count({ list }: { list: CutList<unknown> }) {
  return (
    <>
      {list.count}
      {list.cut_at ? ` (first ${list.cut_at} shown)` : ""}
    </>
  );
}

function PageLinks({ caseId, bookId, pages }: { caseId: number; bookId: number; pages: number[] }) {
  return (
    <>
      {pages.map((p, i) => (
        <span key={p}>
          {i > 0 ? ", " : ""}
          <Link to={pagePath(caseId, bookId, p)}>{p}</Link>
        </span>
      ))}
    </>
  );
}

function FileCard({ caseId, f }: { caseId: number; f: CompletenessFile }) {
  const n = f.not_covered;
  const clean = n.pages_without_text.count + n.pages_without_label.count + n.papers_nothing_read.count + n.model_not_done.count === 0;
  return (
    <Section title={f.file_name}>
      <p>
        <Badge tone={clean ? "ok" : "warn"}>{clean ? "every page and paper covered" : "something not covered"}</Badge>{" "}
        <span className="muted">
          {f.pages.in_file} pages · {f.pages.with_text} with text · {f.pages.blank} blank · {f.pages.labelled} labelled · {f.papers.with_values} of{" "}
          {f.papers.of_parts_that_are_read - f.papers.exact_copies_not_read_twice} papers gave values ({f.papers.values_taken} values)
          {f.language_model.on ? ` · language model read ${f.language_model.papers_read} papers` : " · language model off"}
        </span>
      </p>
      {clean ? null : (
        <ul className="plain-list">
          {n.pages_without_text.count > 0 && (
            <li>
              <strong>
                Pages that are not blank and gave no text: <Count list={n.pages_without_text} />
              </strong>{" "}
              — file pages <PageLinks caseId={caseId} bookId={f.book_id} pages={n.pages_without_text.shown} />
            </li>
          )}
          {n.pages_without_label.count > 0 && (
            <li>
              <strong>
                Pages with no label: <Count list={n.pages_without_label} />
              </strong>{" "}
              — file pages <PageLinks caseId={caseId} bookId={f.book_id} pages={n.pages_without_label.shown} />
            </li>
          )}
          {n.papers_nothing_read.count > 0 && (
            <li>
              <strong>
                Papers from which no value was taken: <Count list={n.papers_nothing_read} />
              </strong>
              <ul>
                {n.papers_nothing_read.shown.map((p) => (
                  <li key={p.span_id}>
                    <Link to={pagePath(caseId, f.book_id, p.first_page)}>{p.pages}</Link> · {p.code} {p.part}
                  </li>
                ))}
              </ul>
            </li>
          )}
          {n.model_not_done.count > 0 && (
            <li>
              <strong>
                Papers the language model failed on or has not read: <Count list={n.model_not_done} />
              </strong>
              <ul>
                {n.model_not_done.shown.map((p) => (
                  <li key={p.span_id}>
                    <Link to={pagePath(caseId, f.book_id, p.first_page)}>{p.pages}</Link> · {p.code} {p.part} — {p.why}
                  </li>
                ))}
              </ul>
            </li>
          )}
        </ul>
      )}
    </Section>
  );
}

/** One screen that answers: was everything read, labelled and taken, and exactly what was not. */
export function CompletenessPage() {
  const { caseId } = useCase();
  const q = useQuery({ queryKey: ["completeness", caseId], queryFn: () => ep.completeness(caseId) });
  return (
    <div>
      <PageHeader
        title="Completeness"
        sub="What was read, labelled and taken from every file, counted from the database, and the exact list of what was not. Complete means the machine did everything it is built to do and no check found anything against it; it does not mean every value is right."
      />
      <QueryView query={q} what="the completeness of this case">
        {(d) => (
          <>
            <p>
              <Badge tone={d.complete ? "ok" : "warn"}>{d.complete ? "Complete" : "Not complete"}</Badge>
            </p>
            {d.not_complete_because.length > 0 && (
              <ul>
                {d.not_complete_because.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
            <div className="kpis">
              <Kpi label="Files" value={d.totals.files} />
              <Kpi label="Pages" value={d.totals.pages} hint={`${d.totals.pages_with_text} with text`} />
              <Kpi label="Pages labelled" value={d.totals.pages_labelled} tone={d.totals.pages_labelled === d.totals.pages ? "ok" : "warn"} />
              <Kpi label="Papers that gave values" value={d.totals.papers_read} hint={`${d.totals.values_taken} values`} />
              <Kpi label="Seizure memos" value={d.totals.seizure_memos} hint={`${d.totals.seized_articles} articles`} />
              <Kpi
                label="Police index lines located"
                value={`${(d.police_index.found ?? 0) + (d.police_index.probable ?? 0)} of ${d.police_index.lines ?? 0}`}
                tone={d.police_index.not_located.count > 0 ? "warn" : "ok"}
              />
            </div>
            {d.files.length === 0 ? <Empty>No file has been uploaded for this case.</Empty> : d.files.map((f) => <FileCard key={f.book_id} caseId={caseId} f={f} />)}
            <Section title={`Police index: lines not located among the pages (${d.police_index.not_located.count})`}>
              {d.police_index.not_located.count === 0 ? (
                <Empty>Every line of the police index was located, or the case has no index.</Empty>
              ) : (
                <>
                  <p className="muted">
                    “Not located” means the system could not tie the line to pages: the paper may be absent from the files, or present without a mark the system can go by.
                  </p>
                  <div className="table-wrap">
                    <table className="table" aria-label="Index lines not located">
                      <thead>
                        <tr>
                          <th scope="col">Line</th>
                          <th scope="col">Paper, as the index describes it</th>
                          <th scope="col">Police sheets</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.police_index.not_located.shown.map((r) => (
                          <tr key={r.serial_no}>
                            <td>{r.serial_no}</td>
                            <td>{r.particulars}</td>
                            <td className="nowrap">{r.from_sheet == null ? "" : r.to_sheet != null && r.to_sheet !== r.from_sheet ? `${r.from_sheet}–${r.to_sheet}` : r.from_sheet}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </Section>
            <Section title="Waiting for a person">
              <p>
                <Link to={`/cases/${caseId}/spans?show=unconfirmed`}>
                  <Count list={d.waiting_for_a_person.labels} /> labels
                </Link>{" "}
                and{" "}
                <Link to={`/cases/${caseId}/issues`}>
                  <Count list={d.waiting_for_a_person.issues} /> issues
                </Link>{" "}
                where a check found something against the machine’s result. Seizure tally: {d.seizure.tally.found} found, {d.seizure.tally.likely} likely,{" "}
                {d.seizure.tally.not_found} not found.
              </p>
              {d.seizure.memos_without_articles.count > 0 && <p>{d.seizure.memos_without_articles.count} seizure memo(s) with no article read.</p>}
              {d.jobs_not_finished.length > 0 && (
                <p>
                  Jobs not finished: {d.jobs_not_finished.map((j) => `#${j.id} ${j.status}${j.last_error ? ` (${j.last_error})` : ""}`).join("; ")}
                </p>
              )}
              {d.stages_that_did_not_start.length > 0 && <p>Stages that did not start: {d.stages_that_did_not_start.map((s) => `${s.stage}: ${s.message}`).join("; ")}</p>}
            </Section>
          </>
        )}
      </QueryView>
    </div>
  );
}
