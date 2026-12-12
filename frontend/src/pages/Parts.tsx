import { useQueries, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { FactCount, FactField, FactRow, FactTable, HeaderSource, Json, Span } from "../api/types";
import { useAuth } from "../auth";
import { Corrected, differs } from "../components/Corrected";
import { DataTable, type CellValue, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Confirmed, Dash, PageHeader, Source } from "../components/kit";
import { useCase } from "../components/Layout";
import { Badge, Dialog, ErrorNote, Field, PageLink, QueryView, Quote, useWrite } from "../components/ui";
import { codeWord, fieldLabel, formatDate, humanise } from "../lib/format";
import { VerifyPanel } from "./VerifyPanel";

export function PartsPage() {
  const { caseId } = useCase();
  const navigate = useNavigate();
  const counts = useQuery({ queryKey: ["fact-counts", caseId], queryFn: () => ep.factCounts(caseId) });
  const columns: Column<FactCount>[] = [
    { id: "part", header: "Part of the charge sheet", value: (t) => t.part, rowHeader: true, cell: (t) => <Link to={`/cases/${caseId}/parts/${t.table}`}>{t.part}</Link> },
    { id: "total", header: "Values read", value: (t) => t.rows_total, align: "right" },
    { id: "confirmed", header: "Confirmed by a person", value: (t) => t.rows_confirmed, align: "right" },
    {
      id: "left",
      header: "Still to confirm",
      value: (t) => t.rows_total - t.rows_confirmed,
      align: "right",
      cell: (t) => (t.rows_total - t.rows_confirmed > 0 ? <Badge tone="warn">{t.rows_total - t.rows_confirmed}</Badge> : t.rows_total > 0 ? <Badge tone="ok">all confirmed</Badge> : <Dash />),
    },
  ];
  return (
    <div>
      <PageHeader
        title="Parts (23-part extraction)"
        sub="The details read from the charge sheet, one table per part. Each value carries its file page and the exact words it was read from. A machine suggests; a person confirms."
        actions={
          <Link className="btn" to={`/cases/${caseId}/parts/header-sources`}>
            Where the header fields were read
          </Link>
        }
      />
      <QueryView query={counts} what="the parts" isEmpty={(d) => d.length === 0} empty="The server returned no extraction tables.">
        {(list) => (
          <>
            {list.every((t) => t.rows_total === 0) && (
              <p className="notice" role="status">
                <strong>Nothing has been read into the parts yet.</strong> The parts are filled by themselves once a charge sheet has been read: first the file is read page by page, then a
                second job, “Extracting the details”, reads the parts from the suggested spans. <Link to="/processing">See on the Processing screen</Link> whether either job is still
                running. If both have ended and this is still empty, no report was found in the file: see the Issues tab.
              </p>
            )}
            <DataTable rows={list} columns={columns} rowKey={(t) => t.table} caption="The parts and how many values each holds" noun="parts" pageSize={0} onRowClick={(t) => navigate(`/cases/${caseId}/parts/${t.table}`)} />
            <VerifyPanel caseId={caseId} />
          </>
        )}
      </QueryView>
    </div>
  );
}

/** One value of a row as plain text or number, for sorting and for the filter box. */
function plain(v: Json | undefined): CellValue {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "object") return JSON.stringify(v);
  return v;
}

function fieldCell(field: FactField, v: Json | undefined) {
  if (v === null || v === undefined || v === "") return <Dash />;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (field.type === "date" && typeof v === "string") return formatDate(v);
  if (typeof v === "object") return <code>{JSON.stringify(v)}</code>;
  if (typeof v === "string" && codeWord(v) !== v) return <span className="nowrap">{codeWord(v)}</span>;
  if (typeof v === "string" && v.length > LONG + 60) return <LongText text={v} />;
  return String(v);
}

/** The words of a whole statement in one cell made its row taller than the screen: the beginning is shown, the rest on request. */
const LONG = 260;
function LongText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <span className={open ? "long-text long-text-open" : "long-text"}>{open ? text : `${text.slice(0, LONG).trimEnd()} …`}</span>
      <button type="button" className="btn-link small" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Show less" : "Show all"}
      </button>
    </>
  );
}

const NUMERIC = new Set(["integer", "numeric", "bigint", "smallint"]);

export function PartTablePage() {
  const { caseId } = useCase();
  const { canWrite } = useAuth();
  const navigate = useNavigate();
  const table = useParams().table ?? "";
  const [withOld, setWithOld] = useState(false);
  const [only, setOnly] = useState(false);
  const [showEmpty, setShowEmpty] = useState(false);
  const tables = useQuery({ queryKey: ["fact-tables"], queryFn: ep.factTables, staleTime: 600_000 });
  const rows = useQuery({ queryKey: ["facts", caseId, table, withOld], queryFn: () => ep.facts(caseId, table, withOld) });
  const [form, setForm] = useState<{ supersedes: FactRow | null } | null>(null);
  const confirm = useWrite((id: number) => ep.confirmFact(caseId, table, id), undefined, "Value confirmed");
  const def = tables.data?.find((t) => t.table === table);
  const fields = def?.fields ?? [];
  // a field that no row of this case fills is left out until asked for, so that the filled ones fit on the screen
  const isEmpty = (name: string) => (rows.data ?? []).every((r) => r[name] === null || r[name] === undefined || r[name] === "");
  const emptyFields = rows.data && rows.data.length > 0 ? fields.filter((f) => isEmpty(f.name)) : [];
  const shownFields = showEmpty ? fields : fields.filter((f) => !emptyFields.includes(f));

  const columns: Column<FactRow>[] = [
    {
      id: "page",
      header: "Source page",
      value: (r) => r.page_ref,
      kind: "nowrap",
      fixed: true,
      cell: (r) => (
        <>
          <PageLink caseId={caseId} bookId={r.book_id} page={r.page_ref} />
          <span className="cell-sub">
            {r.file_name ?? "file name not recorded"}
            {r.region && r.region !== "full" ? ` · ${r.region} of the page` : ""}
          </span>
        </>
      ),
    },
    {
      id: "written",
      header: "As written on the page",
      value: (r) => r.value_as_written,
      kind: "wide",
      fixed: true,
      cell: (r) => (
        <>
          <Quote>{r.value_as_written}</Quote>
          {r.superseded_by != null && (
            <span className="cell-sub">
              <Badge tone="neutral">corrected by value {r.superseded_by}</Badge>
            </span>
          )}
        </>
      ),
    },
    ...shownFields.map(
      (f): Column<FactRow> => ({
        id: `f:${f.name}`,
        header: fieldLabel(f.name),
        value: (r) => {
          const corrected = r.canonical_names?.[f.name];
          const v = r[f.name];
          return typeof v === "string" && differs(corrected, v) ? `${corrected} (${v})` : plain(v);
        },
        align: NUMERIC.has(f.type) ? "right" : undefined,
        kind: f.type === "date" ? "nowrap" : f.name === "full_text" ? "wide" : undefined,
        cell: (r) => {
          const v = r[f.name];
          return typeof v === "string" ? <Corrected canonical={r.canonical_names?.[f.name]} written={v} fallback={fieldCell(f, v)} /> : fieldCell(f, v);
        },
      }),
    ),
    { id: "report", header: "Report", value: (r) => r.report_label },
    { id: "source", header: "Read by", value: (r) => r.created_by, cell: (r) => <Source by={r.created_by} /> },
    { id: "confidence", header: "Confidence", value: (r) => r.confidence, align: "right", hiddenByDefault: true },
    { id: "confirmed", header: "Confirmed by", value: (r) => r.confirmed_by, cell: (r) => <Confirmed by={r.confirmed_by} /> },
    { id: "id", header: "Value number", value: (r) => r.id, kind: "mono", align: "right", hiddenByDefault: true },
  ];
  if (canWrite) {
    columns.push({
      id: "actions",
      header: "Actions",
      kind: "actions",
      fixed: true,
      cell: (r) => (
        <span className="row row-tight">
          {!r.confirmed_by && r.superseded_by == null && (
            <button type="button" className="btn btn-small btn-primary" disabled={confirm.isPending} onClick={() => confirm.mutate(r.id)}>
              Confirm
            </button>
          )}
          {r.superseded_by == null && def && (
            <button type="button" className="btn btn-small" onClick={() => setForm({ supersedes: r })}>
              Correct
            </button>
          )}
        </span>
      ),
    });
  }

  return (
    <div>
      <PageHeader
        title={def ? def.part : humanise(table)}
        back={{ to: `/cases/${caseId}/parts`, label: "All parts" }}
        sub="Every row is one value read from the papers. The source page opens the page it was read from. A name written short or spelt differently shows the corrected name of its person, place or body, with the words as written below it."
        actions={
          <>
            {tables.data && (
              <Field label="Part">
                {(id) => (
                  <select id={id} value={table} onChange={(e) => navigate(`/cases/${caseId}/parts/${e.target.value}`)}>
                    {tables.data.map((t) => (
                      <option key={t.table} value={t.table}>
                        {t.part}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            )}
            {canWrite && def && (
              <button type="button" className="btn btn-primary" onClick={() => setForm({ supersedes: null })}>
                <Icon name="plus" /> Add value
              </button>
            )}
          </>
        }
      />
      <ErrorNote error={tables.error} title="Could not load the list of fields." />
      <ErrorNote error={confirm.error} title="The value was not confirmed." />
      <QueryView query={rows} what="the values">
        {(list) => (
          <DataTable
            key={table}
            rows={only ? list.filter((r) => !r.confirmed_by && r.superseded_by == null) : list}
            columns={columns}
            rowKey={(r) => r.id}
            caption={def ? `Values of ${def.part}` : "Values of this part"}
            noun="values"
            prefsKey={`part.${table}`}
            rowClass={(r) => (r.superseded_by != null ? "row-old" : undefined)}
            empty={only ? "Every value of this part has been confirmed." : "No value has been read or entered for this part."}
            toolbar={
              <>
                <label className="check">
                  <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only values still to confirm
                </label>
                <label className="check">
                  <input type="checkbox" checked={withOld} onChange={(e) => setWithOld(e.target.checked)} /> Also show values that were corrected (superseded)
                </label>
                {emptyFields.length > 0 && (
                  <label className="check">
                    <input type="checkbox" checked={showEmpty} onChange={(e) => setShowEmpty(e.target.checked)} /> Show the {emptyFields.length} column{emptyFields.length === 1 ? "" : "s"} with no value
                  </label>
                )}
              </>
            }
          />
        )}
      </QueryView>
      {form && def && <FactForm def={def} supersedes={form.supersedes} onClose={() => setForm(null)} />}
    </div>
  );
}

function initial(field: FactField, from: FactRow | null): string {
  const v = from?.[field.name];
  if (v === null || v === undefined) return "";
  if (typeof v === "boolean") return v ? "true" : "false";
  return typeof v === "object" ? "" : String(v);
}

/** Turn what was typed into the value sent. Empty = the field is left out (nothing is invented for it). */
export function fieldValue(field: FactField, raw: string): Json | undefined {
  const t = raw.trim();
  if (t === "") return undefined;
  if (field.type === "integer" || field.type === "bigint" || field.type === "smallint") return Number(t);
  if (field.type === "boolean") return t === "true";
  return t;
}

function FactForm({ def, supersedes, onClose }: { def: FactTable; supersedes: FactRow | null; onClose: () => void }) {
  const { caseId, caseData } = useCase();
  const spanQueries = useQueries({ queries: caseData.books.map((b) => ({ queryKey: ["book-spans", b.id], queryFn: () => ep.bookSpans(b.id) })) });
  const spans: Span[] = spanQueries.flatMap((q) => q.data ?? []);
  const spansError = spanQueries.find((q) => q.isError)?.error;
  const [spanId, setSpanId] = useState(supersedes?.span_id != null ? String(supersedes.span_id) : "");
  const [page, setPage] = useState(supersedes?.page_ref != null ? String(supersedes.page_ref) : "");
  const [words, setWords] = useState("");
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(def.fields.map((f) => [f.name, initial(f, supersedes)])));
  const save = useWrite((body: ep.FactInput) => ep.addFact(caseId, def.table, body), onClose, supersedes ? "Correction saved" : "Value added");
  const span = spans.find((s) => String(s.id) === spanId);
  const pageNo = Number(page);
  const pageOk = Boolean(span) && Number.isInteger(pageNo) && span !== undefined && pageNo >= span.start_page && pageNo <= span.end_page;
  const missing = def.fields.filter((f) => !f.nullable && f.type !== "boolean" && (values[f.name] ?? "").trim() === "");
  const badNumbers = def.fields.filter((f) => (f.type === "integer" || f.type === "numeric") && (values[f.name] ?? "").trim() !== "" && !Number.isFinite(Number(values[f.name])));
  const ready = pageOk && words.trim().length > 0 && missing.length === 0 && badNumbers.length === 0;
  const fileOf = (bookId: number) => caseData.books.find((b) => b.id === bookId)?.file_name ?? `file ${bookId}`;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!ready || !span) return;
    const out: Record<string, Json> = {};
    for (const f of def.fields) {
      const v = fieldValue(f, values[f.name] ?? "");
      if (v !== undefined) out[f.name] = v;
    }
    save.mutate({ span_id: span.id, page_ref: pageNo, value_as_written: words.trim(), values: out, supersedes: supersedes?.id ?? null });
  }

  return (
    <Dialog title={supersedes ? `Correct a value: ${def.part}` : `Add a value: ${def.part}`} onClose={onClose} wide>
      <form className="stack" onSubmit={submit}>
        {supersedes ? (
          <p className="muted">
            The correction is a new value. The old one (<Quote>{supersedes.value_as_written}</Quote>) is kept and marked as corrected.
          </p>
        ) : (
          <p className="muted">A value must cite a span and a page inside it, and carry the exact words on the page.</p>
        )}
        <ErrorNote error={spansError} title="Could not load the spans to choose from." />
        <div className="form-grid">
          <Field label="Span the value is read from (required)">
            {(id) => (
              <select id={id} data-autofocus required value={spanId} onChange={(e) => setSpanId(e.target.value)}>
                <option value="">choose a span</option>
                {spans.map((s) => (
                  <option key={s.id} value={s.id}>
                    {fileOf(s.book_id)} · file pp. {s.start_page}-{s.end_page} · {s.code} {s.code_name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="FILE page (required)" hint={span ? `A page of the span: ${span.start_page} to ${span.end_page}.` : "Choose the span first."}>
            {(id) => <input id={id} type="number" required min={span?.start_page} max={span?.end_page} value={page} onChange={(e) => setPage(e.target.value)} />}
          </Field>
        </div>
        <Field label="The exact words on the page (required)" hint="Copy them as written, mistakes included.">
          {(id) => <textarea id={id} rows={3} required maxLength={2000} value={words} onChange={(e) => setWords(e.target.value)} />}
        </Field>
        <fieldset className="form-grid fieldset-plain">
          <legend>Fields of this part</legend>
          {def.fields.map((f) => (
            <Field key={f.name} label={`${fieldLabel(f.name)}${f.nullable ? "" : " (required)"}`}>
              {(id) =>
                f.type === "boolean" ? (
                  <select id={id} value={values[f.name] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}>
                    <option value="">{f.nullable ? "not stated" : "leave to the database default"}</option>
                    <option value="true">yes</option>
                    <option value="false">no</option>
                  </select>
                ) : (
                  <input
                    id={id}
                    type={f.type === "date" ? "date" : f.type === "integer" ? "number" : "text"}
                    inputMode={f.type === "numeric" ? "decimal" : undefined}
                    value={values[f.name] ?? ""}
                    onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                  />
                )
              }
            </Field>
          ))}
        </fieldset>
        {missing.length > 0 && <p className="hint">Still required: {missing.map((f) => fieldLabel(f.name)).join(", ")}.</p>}
        {badNumbers.length > 0 && (
          <p className="error-inline" role="alert">
            Not a number: {badNumbers.map((f) => fieldLabel(f.name)).join(", ")}.
          </p>
        )}
        {span && page !== "" && !pageOk && (
          <p className="error-inline" role="alert">
            File page {page} is outside the chosen span (pages {span.start_page}-{span.end_page}).
          </p>
        )}
        <ErrorNote error={save.error} title="The value was not saved." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!ready || save.isPending}>
            {save.isPending ? "Saving…" : supersedes ? "Save correction" : "Add value"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function HeaderSourcesPage() {
  const { caseId, caseData } = useCase();
  const sources = useQuery({ queryKey: ["header-sources", caseId], queryFn: () => ep.headerSources(caseId) });
  const owner = (s: HeaderSource) => (s.entity === "charge_sheet" ? (caseData.reports.find((r) => r.id === s.entity_id)?.label ?? `report ${s.entity_id}`) : `${humanise(s.entity)} ${s.entity_id}`);
  const columns: Column<HeaderSource>[] = [
    { id: "owner", header: "Belongs to", value: owner },
    { id: "field", header: "Field", value: (s) => fieldLabel(s.field), rowHeader: true },
    { id: "written", header: "As written on the page", value: (s) => s.value_as_written, kind: "wide", cell: (s) => <Quote>{s.value_as_written}</Quote> },
    { id: "norm", header: "Normalised", value: (s) => s.value_normalised },
    { id: "page", header: "Source page", value: (s) => s.page_ref, kind: "nowrap", cell: (s) => <PageLink caseId={caseId} bookId={s.book_id} page={s.page_ref} fileName={s.file_name} /> },
    { id: "source", header: "Read by", value: (s) => s.created_by, cell: (s) => <Source by={s.created_by} /> },
    { id: "confidence", header: "Confidence", value: (s) => s.confidence, align: "right", hiddenByDefault: true },
    { id: "confirmed", header: "Confirmed by", value: (s) => s.confirmed_by, cell: (s) => <Confirmed by={s.confirmed_by} /> },
  ];
  return (
    <div>
      <PageHeader
        title="Where the header fields were read"
        back={{ to: `/cases/${caseId}/parts`, label: "All parts" }}
        sub="For each header field of a report or FIR (parts 3, 4, 6 and 23): the page and the exact words it was taken from."
      />
      <QueryView query={sources} what="the header sources">
        {(list) => (
          <DataTable
            rows={list}
            columns={columns}
            rowKey={(s) => s.id}
            caption="Header fields and where each was read"
            noun="fields"
            prefsKey="header-sources"
            empty="No header field has a recorded source yet. Header sources appear after the extraction stage has run."
          />
        )}
      </QueryView>
    </div>
  );
}
