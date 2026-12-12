import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { ScoreParts, SearchHit } from "../api/types";
import { PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { Badge, Empty, ErrorNote, Field, Loading, QueryView } from "../components/ui";
import { citation, pagePath } from "../lib/format";

export const DEV_EMBEDDER_BANNER = "Development embedder in use: it matches shared words and spellings, not meaning.";

/** Why a hit was returned, in words. A meaning-based (dense) part is never listed without its score. */
export function whyReturned(parts: ScoreParts): string[] {
  const why: string[] = [];
  if (parts.exact) why.push(`exact match of ${parts.exact.matched.map((m) => `“${m}”`).join(", ") || "a term of the question"}`);
  if (parts.keyword) why.push(`keyword match: rank ${parts.keyword.rank}, score ${parts.keyword.score}`);
  if (parts.dense) why.push(`similarity of the text: rank ${parts.dense.rank}, score ${parts.dense.score}`);
  return why;
}

export function SearchPage() {
  const { caseId, caseData } = useCase();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode = params.get("mode") ?? "hybrid";
  const bookId = params.get("book") ?? "";
  const reportId = params.get("report") ?? "";
  const code = params.get("code") ?? "";
  const [draft, setDraft] = useState(q);
  const codes = useQuery({ queryKey: ["segment-codes"], queryFn: ep.segmentCodes, staleTime: 600_000 });
  const result = useQuery({
    queryKey: ["search", caseId, q, mode, bookId, reportId, code],
    queryFn: () => ep.search(caseId, { q, mode, book_id: bookId ? Number(bookId) : null, charge_sheet_id: reportId ? Number(reportId) : null, segment_code: code || null }),
    enabled: q.trim().length >= 2,
    placeholderData: keepPreviousData,
  });

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    setParam("q", draft.trim());
  }

  return (
    <div>
      <PageHeader title="Search" sub="Searches the text of this case only. Put a phrase in “double quotes” to require it exactly; numbers such as 116/02 are always matched exactly." />
      <form className="card stack" onSubmit={submit} role="search">
        <div className="row">
          <Field label="Search for">{(id) => <input id={id} className="input-wide" type="search" minLength={2} maxLength={500} value={draft} onChange={(e) => setDraft(e.target.value)} />}</Field>
          <button type="submit" className="btn btn-primary" disabled={draft.trim().length < 2}>
            Search
          </button>
        </div>
        <div className="row filters">
          <fieldset className="radio-row">
            <legend>How to search</legend>
            {[
              ["hybrid", "Both (words and likeness)"],
              ["exact", "Exact words only"],
              ["semantic", "Likeness only"],
            ].map(([value, label]) => (
              <label key={value} className="check">
                <input type="radio" name="mode" value={value} checked={mode === value} onChange={() => setParam("mode", value === "hybrid" ? "" : (value ?? ""))} /> {label}
              </label>
            ))}
          </fieldset>
          <Field label="File">
            {(id) => (
              <select id={id} value={bookId} onChange={(e) => setParam("book", e.target.value)}>
                <option value="">every file</option>
                {caseData.books.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.file_name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Report">
            {(id) => (
              <select id={id} value={reportId} onChange={(e) => setParam("report", e.target.value)}>
                <option value="">every report</option>
                {caseData.reports.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Segment code">
            {(id) => (
              <select id={id} value={code} onChange={(e) => setParam("code", e.target.value)}>
                <option value="">every code</option>
                {(codes.data?.codes ?? []).map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.code} {c.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <ErrorNote error={codes.error} title="Could not load the segment codes for the filter." />
      </form>

      {q.trim().length < 2 ? (
        <Empty>Type at least two characters and press Search.</Empty>
      ) : (
        <QueryView query={result} what="the search results">
          {(r) => (
            <div aria-busy={result.isFetching}>
              {result.isFetching && <Loading what="Searching" />}
              {r.semantic === false && (
                <p className="banner-warn" role="status">
                  <strong>{DEV_EMBEDDER_BANNER}</strong> <span className="small">(embedder: {r.embedder})</span>
                </p>
              )}
              <p className="muted" role="status">
                {r.hits.length} result{r.hits.length === 1 ? "" : "s"} for <span className="paper-line">“{r.question}”</span> · mode: {r.mode} · words searched:{" "}
                {r.searched.keyword_terms.length ? r.searched.keyword_terms.join(", ") : "none"} · exact terms: {r.searched.exact_terms.length ? r.searched.exact_terms.join(", ") : "none"}
              </p>
              {r.hits.length === 0 ? (
                <Empty>Nothing was found for this search with these filters. “Not found” is an answer; try other words or spellings before treating the record as silent.</Empty>
              ) : (
                <ol className="hits" aria-label="Search results">
                  {r.hits.map((h) => (
                    <Hit key={h.chunk_id} caseId={caseId} hit={h} semantic={r.semantic} />
                  ))}
                </ol>
              )}
            </div>
          )}
        </QueryView>
      )}
    </div>
  );
}

function Hit({ caseId, hit, semantic }: { caseId: number; hit: SearchHit; semantic: boolean }) {
  const why = whyReturned(hit.score_parts);
  const onlyDense = Boolean(hit.score_parts.dense) && !hit.score_parts.keyword && !hit.score_parts.exact;
  return (
    <li className="card hit">
      <p className="row">
        {hit.page_start != null ? (
          <Link className="page-link" to={pagePath(caseId, hit.book_id, hit.page_start)}>
            {citation(hit.file_name, hit.page_start)}
          </Link>
        ) : (
          <span className="muted">{citation(hit.file_name, null)}</span>
        )}
        {hit.page_end != null && hit.page_start != null && hit.page_end !== hit.page_start && <span className="muted small">runs to file p. {hit.page_end}</span>}
        {hit.segment_code ? (
          <span>
            <span className="code">{hit.segment_code}</span> {hit.segment_name ?? ""}
          </span>
        ) : (
          <span className="muted">no segment code</span>
        )}
        {hit.report_label && <Badge tone="neutral">report {hit.report_label}</Badge>}
        <Badge tone="neutral">{hit.book_kind === "supplementary" ? "supplementary file" : "charge sheet file"}</Badge>
        {hit.ocr_uncertain && <Badge tone="warn">reading uncertain: look at the page image</Badge>}
      </p>
      <pre className="paper-text">{hit.text}</pre>
      <p className="why">
        <strong>Why it was returned:</strong> {why.length > 0 ? why.join("; ") : "the server gave no score parts"}. Combined score {hit.score}.
        {onlyDense && <> {semantic ? "Returned on likeness of meaning only: a proposal to read, not a finding." : "Returned on likeness of spelling only: a proposal to read, not a finding."}</>}
      </p>
    </li>
  );
}
