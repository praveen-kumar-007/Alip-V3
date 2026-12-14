import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { Json, MasterAppearance, MasterFir, MasterLine, MasterPart, MasterTable } from "../api/types";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Dash, PageHeader, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { useToast } from "../components/Toast";
import { Badge, Dialog, ErrorNote, Field, PageLink, QueryView, Quote } from "../components/ui";
import { codeWord, formatDate } from "../lib/format";

/* The merged charge sheet tables (D-47, 10 December 2026): the main charge sheet and every supplementary charge sheet of
 * one FIR in one table per part. Each accused, witness, section, document and seizure once, with how many charge sheets
 * name it, its number in each, and the file and page in each. A case with one charge sheet shows the same tables with
 * the same fields, filled from it. The screen only reads. */

const PARTS: { id: MasterPart; label: string; one: string; noun: string }[] = [
  { id: "accused", label: "Accused", one: "Accused", noun: "accused" },
  { id: "witness", label: "Witnesses", one: "Witness", noun: "witnesses" },
  { id: "section", label: "Sections", one: "Section", noun: "sections" },
  { id: "document", label: "Documents read", one: "Document", noun: "documents" },
  { id: "police_list", label: "Police list of documents", one: "Document in the list", noun: "lines" },
  { id: "seizure", label: "Seizures", one: "Seizure memo", noun: "seizures" },
  { id: "paper", label: "Papers", one: "Paper", noun: "papers" },
];
const POSITION: Record<string, string> = { SENT_UP: "Sent up", NOT_SENT_UP: "Not sent up" };

export function masterValue(name: string, v: Json | undefined): string | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "object") return JSON.stringify(v);
  const s = String(v);
  if (name === "list" || name === "final_position") return POSITION[s] ?? codeWord(s);
  if (/^\d{4}-\d\d-\d\d$/.test(s)) return formatDate(s);
  return codeWord(s);
}

/** The charge sheets that name a line, each once, with every number the line has in it: "CS 150/02 (no. 62, 69)". */
export function sheetsOf(line: MasterLine): { id: number; label: string; numbers: string[]; at: MasterAppearance[] }[] {
  const out = new Map<number, { id: number; label: string; numbers: string[]; at: MasterAppearance[] }>();
  for (const a of line.appearances) {
    const s = out.get(a.charge_sheet_id) ?? { id: a.charge_sheet_id, label: a.label, numbers: [], at: [] };
    if (a.no_in_sheet && !s.numbers.includes(a.no_in_sheet)) s.numbers.push(a.no_in_sheet);
    s.at.push(a);
    out.set(a.charge_sheet_id, s);
  }
  return [...out.values()];
}

/** The same page named several times (a section against each accused) is one link. */
function pagesOf(at: MasterAppearance[]): MasterAppearance[] {
  const seen = new Set<string>();
  return at.filter((a) => {
    const k = `${a.book_id}:${a.page}`;
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

type Show = "all" | "every" | "one" | "changes";

export function MasterTablesPage() {
  const { caseId } = useCase();
  const navigate = useNavigate();
  const wanted = useParams().part;
  const part = PARTS.find((p) => p.id === wanted) ?? PARTS[0]!;
  const [firId, setFirId] = useState<number | null>(null);
  const [show, setShow] = useState<Show>("all");
  const [sheet, setSheet] = useState("");
  const [open, setOpen] = useState<MasterLine | null>(null);
  const data = useQuery({ queryKey: ["master", caseId, part.id, firId], queryFn: () => ep.masterTable(caseId, part.id, firId) });
  return (
    <div>
      <PageHeader
        title="Merged charge sheets"
        sub="The main charge sheet and every supplementary charge sheet of the FIR in one table: each name once, how many charge sheets name it, its number in each, and the file and page in each. The separate lists under Parts stay as they are."
      />
      <Tabs
        label="Merged tables"
        tabs={PARTS.map((p) => ({ id: p.id, label: p.label }))}
        active={part.id}
        onChange={(id) => {
          setOpen(null);
          navigate(`/cases/${caseId}/merged/${id}`);
        }}
      />
      <QueryView query={data} what="the merged table">
        {(t) => {
          const fir = t.firs.find((f) => f.fir_id === t.fir_id);
          if (!fir) {
            return (
              <p className="notice" role="status">
                No charge sheet has been read for this case yet. Upload the main charge sheet, and each supplementary charge sheet, with “Upload charge sheet”.
              </p>
            );
          }
          return (
            <>
              <Sheets fir={fir} firs={t.firs} onFir={(id) => { setFirId(id); setSheet(""); setOpen(null); }} />
              <Lines key={part.id} caseId={caseId} part={part} table={t} fir={fir} show={show} setShow={setShow} sheet={sheet} setSheet={setSheet} onOpen={setOpen} />
            </>
          );
        }}
      </QueryView>
      {open && data.data && <LineDialog caseId={caseId} line={open} table={data.data} onClose={() => setOpen(null)} />}
    </div>
  );
}

function Sheets({ fir, firs, onFir }: { fir: MasterFir; firs: MasterFir[]; onFir: (id: number) => void }) {
  return (
    <div className="master-sheets">
      {firs.length > 1 ? (
        <Field label="FIR">
          {(id) => (
            <select id={id} value={fir.fir_id} onChange={(e) => onFir(Number(e.target.value))}>
              {firs.map((f) => (
                <option key={f.fir_id} value={f.fir_id}>
                  {f.fir_no} ({f.sheets_counted} {f.sheets_counted === 1 ? "charge sheet" : "charge sheets"})
                </option>
              ))}
            </select>
          )}
        </Field>
      ) : (
        <p>
          <strong>FIR {fir.fir_no}</strong>
        </p>
      )}
      <ul className="master-sheet-list" aria-label="Charge sheets merged here">
        {fir.charge_sheets.map((s) => (
          <li key={s.charge_sheet_id}>
            <strong>{s.label}</strong> <Badge tone={s.report_type === "original" ? "info" : "neutral"}>{s.type_word}</Badge>
            {s.report_date && <span className="muted small"> {formatDate(s.report_date)}</span>}
            {s.court_case_no && <span className="muted small"> · Court case no. {s.court_case_no}</span>}
            {!s.counts && <span className="muted small"> (listed, not counted)</span>}
          </li>
        ))}
      </ul>
      {fir.single && (
        <p className="muted small" role="status">
          This FIR has one charge sheet, so every field is filled from it. When a supplementary charge sheet is uploaded with “Upload charge sheet”, it is merged in here by itself.
        </p>
      )}
    </div>
  );
}

function Lines({
  caseId, part, table, fir, show, setShow, sheet, setSheet, onOpen,
}: {
  caseId: number; part: (typeof PARTS)[number]; table: MasterTable; fir: MasterFir; show: Show; setShow: (s: Show) => void; sheet: string; setSheet: (s: string) => void;
  onOpen: (l: MasterLine) => void;
}) {
  const toast = useToast();
  const [exporting, setExporting] = useState<"pdf" | "csv" | null>(null);
  const [exportError, setExportError] = useState<unknown>(null);
  const lines = fir.single
    ? table.lines
    : table.lines.filter(
        (l) =>
          (show === "all" || (show === "every" && l.named_in === l.sheets_in_fir) || (show === "one" && l.named_in === 1) || (show === "changes" && l.changes.length > 0)) &&
          (sheet === "" || l.appearances.some((a) => String(a.charge_sheet_id) === sheet)),
      );
  const words = [
    show === "every" ? "named in every charge sheet" : show === "one" ? "named in only one charge sheet" : show === "changes" ? "with a change" : "all",
    sheet ? `named in ${fir.charge_sheets.find((s) => String(s.charge_sheet_id) === sheet)?.label ?? ""}` : "",
  ].filter(Boolean).join(", ");

  function keep(fmt: "pdf" | "csv") {
    setExporting(fmt);
    setExportError(null);
    ep.exportMaster(caseId, fmt, { part: part.id, fir_id: fir.fir_id, keys: lines.map((l) => l.merge_key), selection: fir.single ? "all" : words })
      .then(({ blob, fileName }) => {
        const name = fileName ?? `merged-${part.id}-case-${caseId}.${fmt}`;
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = name;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        toast(`${name} was downloaded`);
      })
      .catch((err: unknown) => setExportError(err))
      .finally(() => setExporting(null));
  }

  const columns: Column<MasterLine>[] = [
    {
      id: "name",
      header: part.one,
      value: (l) => l.name,
      rowHeader: true,
      fixed: true,
      kind: "medium",
      cell: (l) => (
        <>
          <button type="button" className="link-button" onClick={() => onOpen(l)}>
            {l.name}
          </button>
          {l.not_linked && <span className="cell-sub">not linked to a person: shown by itself</span>}
        </>
      ),
    },
    {
      id: "named",
      header: part.id === "paper" ? "Filed in" : "Named in",
      value: (l) => l.named_in,
      fixed: true,
      kind: "nowrap",
      cell: (l) => (
        <strong>
          {l.named_in} of {l.sheets_in_fir}
        </strong>
      ),
    },
    ...(fir.single
      ? []
      : fir.charge_sheets
          .filter((s) => s.counts)
          .map(
            (s): Column<MasterLine> => ({
              // one column for each charge sheet: the number it gives the line, and the page (the user's schema paper)
              id: `cs:${s.charge_sheet_id}`,
              header: s.label,
              kind: "nowrap",
              value: (l) => l.appearances.filter((a) => a.charge_sheet_id === s.charge_sheet_id).map((a) => a.no_in_sheet ?? "named").join(", ") || null,
              cell: (l) => {
                const at = pagesOf(l.appearances.filter((a) => a.charge_sheet_id === s.charge_sheet_id));
                if (at.length === 0) return <Dash />;
                return (
                  <>
                    {at.slice(0, 3).map((a) => (
                      <div key={a.row_id}>
                        {a.no_in_sheet ? <strong>no. {a.no_in_sheet}</strong> : null}
                        {part.id === "accused" && a.fields.list != null ? <span> {masterValue("list", a.fields.list)?.toLowerCase()}</span> : null}{" "}
                        <PageLink caseId={caseId} bookId={a.book_id} page={a.page} />
                      </div>
                    ))}
                    {at.length > 3 && <span className="muted small">and {at.length - 3} more</span>}
                  </>
                );
              },
            }),
          )),
    {
      id: "sheets",
      hiddenByDefault: !fir.single,
      header: "Charge sheets",
      value: (l) => sheetsOf(l).map((s) => (s.numbers.length ? `${s.label} (no. ${s.numbers.join(", ")})` : s.label)).join("; "),
      kind: "medium",
    },
    {
      id: "where",
      hiddenByDefault: !fir.single,
      header: "Where written",
      value: (l) => l.appearances[0]?.page ?? null,
      kind: "medium",
      cell: (l) => (
        <>
          {sheetsOf(l).map((s) => {
            const at = pagesOf(s.at);
            return (
              <div key={s.id}>
                {!fir.single && <span className="muted small">{s.label}: </span>}
                {at.slice(0, 3).map((a, i) => (
                  <span key={a.row_id}>
                    {i > 0 ? ", " : ""}
                    <PageLink caseId={caseId} bookId={a.book_id} page={a.page} />
                  </span>
                ))}
                {at.length > 3 && <span className="muted small"> and {at.length - 3} more</span>}
              </div>
            );
          })}
        </>
      ),
    },
    ...(fir.single
      ? []
      : [
          {
            id: "changes",
            header: "What the later charge sheets changed",
            value: (l: MasterLine) => l.changes.join("; ") || null,
            kind: "medium" as const,
            cell: (l: MasterLine) => (l.changes.length === 0 ? <Dash /> : <>{l.changes.map((c) => <div key={c}>{c}</div>)}</>),
          },
        ]),
    ...table.fields.map(
      (f): Column<MasterLine> => ({
        id: `f:${f.name}`,
        header: f.label,
        value: (l) => masterValue(f.name, l.fields[f.name]),
        kind: "medium",
        cell: (l) => {
          const v = masterValue(f.name, l.fields[f.name]);
          if (v === null) return <Dash />;
          return (
            <>
              {v}
              {l.named_in > 1 && l.differing_fields.includes(f.name) && <span className="cell-sub">differs between charge sheets</span>}
            </>
          );
        },
      }),
    ),
  ];

  return (
    <>
      <ErrorNote error={exportError} title="The file was not made." />
      <DataTable
        key={`${part.id}.${fir.single}`}
        rows={lines}
        columns={columns}
        rowKey={(l) => l.merge_key}
        caption={`Merged table: ${part.label}`}
        noun={part.noun}
        prefsKey={`master.${part.id}.${fir.single ? "one" : "many"}`}
        onRowClick={onOpen}
        empty={table.lines.length === 0 ? `Nothing has been read for “${part.label}” from the ${fir.single ? "charge sheet" : "charge sheets"} yet.` : "No line matches these filters."}
        toolbar={
          <>
            {!fir.single && (
              <>
                <Field label="Show">
                  {(id) => (
                    <select id={id} value={show} onChange={(e) => setShow(e.target.value as Show)}>
                      <option value="all">All</option>
                      <option value="every">Named in every charge sheet</option>
                      <option value="one">Named in only one</option>
                      <option value="changes">Only changes</option>
                    </select>
                  )}
                </Field>
                <Field label="Charge sheet">
                  {(id) => (
                    <select id={id} value={sheet} onChange={(e) => setSheet(e.target.value)}>
                      <option value="">Any</option>
                      {fir.charge_sheets.map((s) => (
                        <option key={s.charge_sheet_id} value={s.charge_sheet_id}>
                          {s.label}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              </>
            )}
            <button type="button" className="btn btn-small" disabled={exporting !== null || lines.length === 0} onClick={() => keep("pdf")}>
              <Icon name="download" /> {exporting === "pdf" ? "Preparing…" : `Export ${lines.length} as PDF`}
            </button>
            <button type="button" className="btn btn-small" disabled={exporting !== null || lines.length === 0} onClick={() => keep("csv")}>
              <Icon name="download" /> {exporting === "csv" ? "Preparing…" : "CSV"}
            </button>
          </>
        }
      />
    </>
  );
}

/** One line in full: every charge sheet that names it side by side, each with its number, its page and its words. */
function LineDialog({ caseId, line, table, onClose }: { caseId: number; line: MasterLine; table: MasterTable; onClose: () => void }) {
  return (
    <Dialog title={line.name} onClose={onClose} wide>
      <div className="stack">
        <p>
          Named in <strong>{line.named_in}</strong> of {line.sheets_in_fir} {line.sheets_in_fir === 1 ? "charge sheet" : "charge sheets"} of this FIR.
          {line.changes.length > 0 && ` ${line.changes.join(". ")}.`}
        </p>
        <div className="master-scroll">
          <table className="table" aria-label={`${line.name}: in each charge sheet`}>
            <thead>
              <tr>
                <th scope="col">Field</th>
                {line.appearances.map((a) => (
                  <th scope="col" key={a.row_id}>
                    {a.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Number in it</th>
                {line.appearances.map((a) => (
                  <td key={a.row_id}>{a.no_in_sheet ?? <Dash />}</td>
                ))}
              </tr>
              <tr>
                <th scope="row">File and page</th>
                {line.appearances.map((a) => (
                  <td key={a.row_id}>
                    <PageLink caseId={caseId} bookId={a.book_id} page={a.page} fileName={a.file_name} />
                    {a.printed_page && <span className="cell-sub">printed page {a.printed_page}</span>}
                  </td>
                ))}
              </tr>
              <tr>
                <th scope="row">As written</th>
                {line.appearances.map((a) => (
                  <td key={a.row_id}>
                    <Quote>{a.value_as_written}</Quote>
                  </td>
                ))}
              </tr>
              {table.fields.map((f) => (
                <tr key={f.name} className={line.differing_fields.includes(f.name) ? "master-differs" : undefined}>
                  <th scope="row">
                    {f.label}
                    {line.differing_fields.includes(f.name) && <span className="cell-sub">differs</span>}
                  </th>
                  {line.appearances.map((a) => (
                    <td key={a.row_id}>{masterValue(f.name, f.name === "final_position" ? a.fields.list : a.fields[f.name]) ?? <Dash />}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Dialog>
  );
}
