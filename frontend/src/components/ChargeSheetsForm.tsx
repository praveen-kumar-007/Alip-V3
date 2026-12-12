import type { SaidSheet } from "../api/types";
import { Icon } from "./icons";
import { Field } from "./ui";

/* Which charge sheets a file holds, said by the person who knows it (D-48). Used at upload and to correct a file later.
 * A page may belong to one charge sheet only; pages given to none are kept as "other papers". */

export interface SheetRow {
  name: string;
  kind: SaidSheet["kind"];
  report_date: string;
  fir_no: string;
  start_page: string;
  end_page: string;
}

export const emptyRow = (kind: SheetRow["kind"], fir = ""): SheetRow => ({ name: "", kind, report_date: "", fir_no: fir, start_page: "", end_page: "" });

/** What is wrong with the rows, in plain words. The server checks the same things again. */
export function sheetProblems(rows: SheetRow[], pageCount: number | null): string[] {
  const out: string[] = [];
  const spans: [number, number][] = [];
  rows.forEach((r, i) => {
    const what = r.name.trim() ? `“${r.name.trim()}”` : `Charge sheet ${i + 1}`;
    if (!r.name.trim()) out.push(`Charge sheet ${i + 1}: give its number, or a name if the paper has no number.`);
    const a = r.start_page === "" ? 1 : Number(r.start_page);
    const z = r.end_page === "" ? (pageCount ?? Number.POSITIVE_INFINITY) : Number(r.end_page);
    if (!Number.isInteger(a) || a < 1 || z < a || (r.end_page !== "" && !Number.isInteger(z)) || (pageCount != null && z > pageCount)) out.push(`${what}: check the pages${pageCount != null ? ` (the file has ${pageCount})` : ""}.`);
    else spans.push([a, z]);
  });
  spans.sort((x, y) => x[0] - y[0]);
  for (let i = 1; i < spans.length; i++) {
    if (spans[i]![0] <= spans[i - 1]![1]) {
      out.push(`Page ${spans[i]![0]} is given to two charge sheets.`);
      break;
    }
  }
  return out;
}

export const toSaid = (rows: SheetRow[]): SaidSheet[] =>
  rows.map((r) => ({
    name: r.name.trim(), kind: r.kind, report_date: r.report_date || null, fir_no: r.fir_no.trim() || null,
    start_page: r.start_page === "" ? null : Number(r.start_page), end_page: r.end_page === "" ? null : Number(r.end_page),
  }));

export function ChargeSheetsForm({ rows, onChange, known, disabled }: { rows: SheetRow[]; onChange: (rows: SheetRow[]) => void; known: string[]; disabled?: boolean }) {
  const set = (i: number, part: Partial<SheetRow>) => onChange(rows.map((r, n) => (n === i ? { ...r, ...part } : r)));
  return (
    <div className="stack">
      <datalist id="known-charge-sheets">
        {known.map((k) => (
          <option key={k} value={k} />
        ))}
      </datalist>
      {rows.map((r, i) => (
        <fieldset key={i} className="sheet-row" aria-label={`Charge sheet ${i + 1}`}>
          <legend>Charge sheet {i + 1}</legend>
          <div className="form-grid">
            <Field label="Number or name (required)" hint="As 146/02. If the paper has no number, give a name, as CS 2008.">
              {(id) => <input id={id} list="known-charge-sheets" maxLength={60} disabled={disabled} value={r.name} onChange={(e) => set(i, { name: e.target.value })} />}
            </Field>
            <Field label="Kind">
              {(id) => (
                <select id={id} disabled={disabled} value={r.kind} onChange={(e) => set(i, { kind: e.target.value as SheetRow["kind"] })}>
                  <option value="original">Main charge sheet</option>
                  <option value="supplementary">Supplementary charge sheet</option>
                  <option value="further">Further report</option>
                </select>
              )}
            </Field>
            <Field label="Date">{(id) => <input id={id} type="date" disabled={disabled} value={r.report_date} onChange={(e) => set(i, { report_date: e.target.value })} />}</Field>
            <Field label="FIR number" hint="May be left empty once the case has its one FIR.">
              {(id) => <input id={id} maxLength={60} disabled={disabled} value={r.fir_no} onChange={(e) => set(i, { fir_no: e.target.value })} />}
            </Field>
            <Field label="From file page" hint="Empty: the first page">
              {(id) => <input id={id} type="number" min={1} disabled={disabled} value={r.start_page} onChange={(e) => set(i, { start_page: e.target.value })} />}
            </Field>
            <Field label="To file page" hint="Empty: the last page">
              {(id) => <input id={id} type="number" min={1} disabled={disabled} value={r.end_page} onChange={(e) => set(i, { end_page: e.target.value })} />}
            </Field>
          </div>
          {rows.length > 1 && (
            <button type="button" className="btn btn-small" disabled={disabled} onClick={() => onChange(rows.filter((_, n) => n !== i))}>
              Remove this one
            </button>
          )}
        </fieldset>
      ))}
      <div className="row">
        <button type="button" className="btn btn-small" disabled={disabled} onClick={() => onChange([...rows, emptyRow("supplementary", rows[0]?.fir_no ?? "")])}>
          <Icon name="plus" /> Another charge sheet in this file
        </button>
      </div>
      <p className="muted small">
        File page 1 is the first page of the PDF. One charge sheet in two files: give the same number in both. Its pages in two places of one file: add it twice. Pages you give to no
        charge sheet (papers of another case) are kept, but nothing on them enters the tables.
      </p>
    </div>
  );
}
