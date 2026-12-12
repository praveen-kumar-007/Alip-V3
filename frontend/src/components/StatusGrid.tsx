import { useEffect, useRef, useState } from "react";
import type { BoardCell, BoardCode, BoardReport } from "../api/types";
import { formatDate } from "../lib/format";
import { statusLabel, statusTone } from "./StatusBadge";

export interface GridPosition {
  row: number;
  col: number;
}

/** Where an arrow key takes the focus. Pure, so it can be tested without a screen. */
export function moveFocus(pos: GridPosition, key: string, rows: number, cols: number, ctrl = false): GridPosition {
  const clamp = (n: number, max: number) => Math.max(0, Math.min(max - 1, n));
  switch (key) {
    case "ArrowUp":
      return { row: clamp(pos.row - 1, rows), col: pos.col };
    case "ArrowDown":
      return { row: clamp(pos.row + 1, rows), col: pos.col };
    case "ArrowLeft":
      return { row: pos.row, col: clamp(pos.col - 1, cols) };
    case "ArrowRight":
      return { row: pos.row, col: clamp(pos.col + 1, cols) };
    case "Home":
      return ctrl ? { row: 0, col: 0 } : { row: pos.row, col: 0 };
    case "End":
      return ctrl ? { row: rows - 1, col: cols - 1 } : { row: pos.row, col: cols - 1 };
    case "PageUp":
      return { row: clamp(pos.row - 10, rows), col: pos.col };
    case "PageDown":
      return { row: clamp(pos.row + 10, rows), col: pos.col };
    default:
      return pos;
  }
}

/**
 * The status board: rows = the required codes, columns = the reports. One cell is in the tab order
 * (roving tabindex); arrow keys move, Enter or Space opens the cell. Each cell says its status in words.
 */
export function StatusGrid({
  codes,
  reports,
  cells,
  onOpen,
}: {
  codes: BoardCode[];
  reports: BoardReport[];
  cells: BoardCell[];
  onOpen: (code: BoardCode, report: BoardReport, cell: BoardCell | null) => void;
}) {
  const [pos, setPos] = useState<GridPosition>({ row: 0, col: 0 });
  const refs = useRef(new Map<string, HTMLTableCellElement>());
  const shouldFocus = useRef(false);
  const byKey = new Map(cells.map((c) => [`${c.code}|${c.charge_sheet_id}`, c]));
  const row = Math.min(pos.row, Math.max(0, codes.length - 1));
  const col = Math.min(pos.col, Math.max(0, reports.length - 1));

  useEffect(() => {
    if (!shouldFocus.current) return;
    shouldFocus.current = false;
    refs.current.get(`${row}|${col}`)?.focus();
  }, [row, col]);

  function onKeyDown(e: React.KeyboardEvent, r: number, c: number) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      const code = codes[r];
      const report = reports[c];
      if (code && report) onOpen(code, report, byKey.get(`${code.code}|${report.id}`) ?? null);
      return;
    }
    const next = moveFocus({ row: r, col: c }, e.key, codes.length, reports.length, e.ctrlKey);
    if (next.row !== r || next.col !== c) {
      e.preventDefault();
      shouldFocus.current = true;
      setPos(next);
    }
  }

  return (
    <div className="table-wrap">
      <table className="grid" role="grid" aria-label="Status board: required parts by report" aria-rowcount={codes.length + 1} aria-colcount={reports.length + 1}>
        <thead>
          <tr role="row">
            <th role="columnheader" scope="col">
              Required part
            </th>
            {reports.map((r) => (
              <th key={r.id} role="columnheader" scope="col">
                <span className="grid-report">{r.label}</span>
                <span className="grid-report-meta">
                  {r.report_type === "original" ? "main" : r.report_type} · {r.report_date ? formatDate(r.report_date) : "date not stated"}
                  {r.known_from_summary_only ? " · known from summary only" : ""}
                </span>
                {r.court_case_no && <span className="grid-report-meta">Court case no. {r.court_case_no}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {codes.map((code, r) => (
            <tr key={code.code} role="row">
              <th role="rowheader" scope="row">
                <span className="code">{code.code}</span> {code.name}
              </th>
              {reports.map((report, c) => {
                const cell = byKey.get(`${code.code}|${report.id}`) ?? null;
                const label = statusLabel(cell?.status);
                const active = r === row && c === col;
                return (
                  <td
                    key={report.id}
                    role="gridcell"
                    ref={(el) => {
                      if (el) refs.current.set(`${r}|${c}`, el);
                      else refs.current.delete(`${r}|${c}`);
                    }}
                    tabIndex={active ? 0 : -1}
                    className={`grid-cell cell-${statusTone(cell?.status)}`}
                    aria-label={`${code.code} ${code.name}, ${report.label}: ${label}`}
                    onClick={() => {
                      setPos({ row: r, col: c });
                      onOpen(code, report, cell);
                    }}
                    onFocus={() => setPos({ row: r, col: c })}
                    onKeyDown={(e) => onKeyDown(e, r, c)}
                  >
                    <span className="cell-status">{label}</span>
                    {cell && (
                      <span className="cell-meta">
                        {cell.confirmed_by ? `confirmed by ${cell.confirmed_by}` : "not confirmed by a person"}
                        {cell.spans?.length ? ` · ${cell.spans.length} span${cell.spans.length === 1 ? "" : "s"}` : ""}
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
