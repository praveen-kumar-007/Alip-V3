import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { CaseListItem } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Dash, EmptyState, FilterChips, PageHeader } from "../components/kit";
import { Badge, Dialog, ErrorNote, Field, QueryView, useWrite } from "../components/ui";
import { formatDateTime } from "../lib/format";

/** The filters of the list. Each one is decided from the counts GET /cases returns for the case. */
const STATES: { id: string; label: string; test: (c: CaseListItem) => boolean }[] = [
  { id: "issues", label: "With open issues", test: (c) => c.open_issues > 0 },
  { id: "processing", label: "Files being read", test: (c) => c.files_processing > 0 },
  { id: "review", label: "Files waiting for review", test: (c) => c.books - c.files_finished - c.files_processing - c.files_failed > 0 },
  { id: "failed", label: "With a failed file", test: (c) => c.files_failed > 0 },
  { id: "finished", label: "Every file finished", test: (c) => c.books > 0 && c.files_finished === c.books },
  { id: "empty", label: "No file uploaded yet", test: (c) => c.books === 0 },
];

/** In words: where the files of a case stand. */
export function FileProgress({ c }: { c: CaseListItem }) {
  if (c.books === 0) return <Badge tone="pending">no file yet</Badge>;
  const review = c.books - c.files_finished - c.files_processing - c.files_failed;
  return (
    <span className="prov">
      {c.files_failed > 0 && <Badge tone="bad">{c.files_failed} failed</Badge>}
      {c.files_processing > 0 && <Badge tone="info">{c.files_processing} being read</Badge>}
      {review > 0 && <Badge tone="warn">{review} in review</Badge>}
      {c.files_finished > 0 && <Badge tone="ok">{c.files_finished} finished</Badge>}
    </span>
  );
}

export function CasesPage() {
  const { canWrite } = useAuth();
  const navigate = useNavigate();
  const cases = useQuery({ queryKey: ["cases"], queryFn: ep.listCases });
  const [creating, setCreating] = useState(false);
  const [params, setParams] = useSearchParams();
  const state = params.get("state") ?? "";
  const active = STATES.find((s) => s.id === state);

  function setState(next: string) {
    const p = new URLSearchParams(params);
    if (next) p.set("state", next);
    else p.delete("state");
    setParams(p, { replace: true });
  }

  const columns: Column<CaseListItem>[] = [
    {
      id: "label",
      header: "Case",
      value: (c) => c.label,
      rowHeader: true,
      fixed: true,
      cell: (c) => (
        <>
          <Link to={`/cases/${c.id}`}>{c.label}</Link>
          {c.notes && <span className="cell-sub">{c.notes}</span>}
        </>
      ),
    },
    { id: "fir", header: "FIR number", value: (c) => c.fir_numbers, kind: "mono" },
    { id: "station", header: "Police station", value: (c) => c.police_stations },
    { id: "court", header: "Court", value: (c) => c.court },
    { id: "progress", header: "Files", value: (c) => c.books, sortable: true, cell: (c) => <FileProgress c={c} /> },
    { id: "pages", header: "Pages", value: (c) => c.pages, align: "right" },
    { id: "reports", header: "Reports", value: (c) => c.reports, align: "right" },
    {
      id: "issues",
      header: "Open issues",
      value: (c) => c.open_issues,
      align: "right",
      cell: (c) => (c.open_issues > 0 ? <Link to={`/cases/${c.id}/issues`}>{c.open_issues}</Link> : 0),
    },
    { id: "activity", header: "Last activity", value: (c) => c.last_activity, kind: "nowrap", cell: (c) => (c.last_activity ? formatDateTime(c.last_activity) : <Dash />) },
    { id: "created", header: "Created", value: (c) => c.created_at, kind: "nowrap", cell: (c) => formatDateTime(c.created_at), hiddenByDefault: true },
    { id: "by", header: "Created by", value: (c) => c.created_by, hiddenByDefault: true },
    { id: "id", header: "Case number", value: (c) => c.id, kind: "mono", align: "right", hiddenByDefault: true },
  ];

  return (
    <div>
      <PageHeader
        title="Cases"
        sub="Every case you may open. Click a row to open the case."
        actions={
          canWrite && (
            <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
              <Icon name="plus" /> New case
            </button>
          )
        }
      />
      <QueryView query={cases} what="the cases">
        {(list) =>
          list.length === 0 ? (
            <EmptyState
              icon="cases"
              title="No case is open to you yet"
              actions={
                canWrite && (
                  <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
                    Create the first case
                  </button>
                )
              }
            >
              <p>{canWrite ? "Create a case, then upload its charge sheet PDF." : "An administrator adds you to a case. Until then there is nothing to show here."}</p>
            </EmptyState>
          ) : (
            <>
              <FilterChips chips={active ? [{ label: active.label, onRemove: () => setState("") }] : []} onClear={() => setState("")} />
              <DataTable
                rows={active ? list.filter(active.test) : list}
                columns={columns}
                rowKey={(c) => c.id}
                caption="Cases you can open"
                noun="cases"
                filterLabel="Search by label, FIR number, court or police station"
                prefsKey="cases"
                initialSort={{ id: "label", dir: "asc" }}
                onRowClick={(c) => navigate(`/cases/${c.id}`)}
                empty={active ? `No case is in the state “${active.label}”.` : "No case."}
                toolbar={
                  <Field label="Show">
                    {(id) => (
                      <select id={id} value={state} onChange={(e) => setState(e.target.value)}>
                        <option value="">all cases</option>
                        {STATES.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.label}
                          </option>
                        ))}
                      </select>
                    )}
                  </Field>
                }
              />
            </>
          )
        }
      </QueryView>
      {creating && <CreateCase onClose={() => setCreating(false)} />}
    </div>
  );
}

export function CreateCase({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [label, setLabel] = useState("");
  const [court, setCourt] = useState("");
  const [notes, setNotes] = useState("");
  const create = useWrite(ep.createCase, (made) => navigate(`/cases/${made.id}`), "Case created");

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate({ label: label.trim(), court: court.trim() || null, notes: notes.trim() || null });
  }

  return (
    <Dialog title="New case" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <p className="muted">Only the label is required. The FIR number, police station and sections are read from the charge sheet after you upload it.</p>
        <Field label="Case label (required)" hint="2 to 120 characters. Each case needs its own label.">
          {(id) => <input id={id} data-autofocus required minLength={2} maxLength={120} value={label} onChange={(e) => setLabel(e.target.value)} />}
        </Field>
        <Field label="Court (optional)">{(id) => <input id={id} maxLength={200} value={court} onChange={(e) => setCourt(e.target.value)} />}</Field>
        <Field label="Notes (optional)">{(id) => <textarea id={id} rows={3} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />}</Field>
        <ErrorNote error={create.error} title="The case was not created." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={create.isPending || label.trim().length < 2}>
            {create.isPending ? "Creating…" : "Create case"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
