import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import * as ep from "../api/endpoints";
import type { Json, VerifyChange } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Badge, Dialog, ErrorNote, PageLink, QueryView, Quote, useWrite } from "../components/ui";
import { fieldLabel, formatDate, humanise } from "../lib/format";

const WORD: Record<VerifyChange["verdict"], string> = { fixed: "corrected", duplicate: "read twice: taken out", wrong: "not on the page: taken out", refused: "proposed, not applied" };
const TONE: Record<VerifyChange["verdict"], "ok" | "warn" | "neutral" | "info"> = { fixed: "info", duplicate: "warn", wrong: "warn", refused: "neutral" };

function show(v: Json | undefined): string {
  if (v === null || v === undefined || v === "") return "empty";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

/** What Claude found when it read every value again, a few at a time, and what was put right (D-55). Every change can be put back. */
export function VerifyPanel({ caseId }: { caseId: number }) {
  const { canWrite } = useAuth();
  const report = useQuery({ queryKey: ["verify", caseId], queryFn: () => ep.verifyReport(caseId), refetchInterval: (q) => (q.state.data?.runs.some((r) => r.status === "queued" || r.status === "running") ? 10_000 : false) });
  const [asking, setAsking] = useState(false);
  const undo = useWrite((id: number) => ep.undoVerification(id), undefined, "The change was put back");
  const columns: Column<VerifyChange>[] = [
    { id: "verdict", header: "What was done", value: (c) => c.verdict, cell: (c) => (c.undone_at ? <Badge tone="neutral">put back</Badge> : <Badge tone={TONE[c.verdict]}>{WORD[c.verdict]}</Badge>) },
    { id: "part", header: "Part", value: (c) => humanise(c.table_name) },
    { id: "page", header: "Page", value: (c) => c.page, kind: "nowrap", cell: (c) => (c.book_id && c.page ? <PageLink caseId={caseId} bookId={c.book_id} page={c.page} /> : "—") },
    { id: "value", header: "The value", value: (c) => c.as_written, kind: "wide", cell: (c) => (c.as_written ? <Quote>{c.as_written}</Quote> : "—") },
    {
      id: "change",
      header: "Change",
      value: (c) => JSON.stringify(c.after),
      kind: "wide",
      cell: (c) =>
        c.verdict === "fixed" && c.after ? (
          <ul className="plain">
            {Object.keys(c.after).map((k) => (
              <li key={k}>
                <strong>{fieldLabel(k)}</strong>: {show(c.before?.[k])} → {show(c.after?.[k])}
                {c.proof.find((p) => p.field === k) && (
                  <span className="cell-sub">
                    p. {c.proof.find((p) => p.field === k)?.page}: <Quote>{c.proof.find((p) => p.field === k)?.quote ?? ""}</Quote>
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : c.verdict === "duplicate" ? (
          `the same as value ${c.duplicate_of}`
        ) : (
          "—"
        ),
    },
    { id: "reason", header: "Why", value: (c) => c.reason, kind: "wide" },
    { id: "when", header: "When", value: (c) => c.created_at, kind: "nowrap", cell: (c) => formatDate(c.created_at) },
  ];
  if (canWrite) {
    columns.push({
      id: "actions",
      header: "Actions",
      kind: "actions",
      cell: (c) =>
        c.verdict !== "refused" && !c.undone_at ? (
          <button type="button" className="btn btn-small" disabled={undo.isPending} onClick={() => undo.mutate(c.id)}>
            Put back
          </button>
        ) : null,
    });
  }
  return (
    <section className="card stack" aria-label="Every value checked again">
      <div className="row row-between">
        <div>
          <h2>Every value checked again</h2>
          <p className="muted small">
            When every file of an upload has been read, Claude (Opus, high effort) reads each value again against its page, a few at a time, with the whole list of the part in view. A
            value read wrong is corrected, one read twice or not on the page is taken out, each only on proof from the page. Nothing a person confirmed is touched. Every change can be put
            back.
          </p>
        </div>
        {canWrite && (
          <button type="button" className="btn" onClick={() => setAsking(true)}>
            Check every value now
          </button>
        )}
      </div>
      <ErrorNote error={undo.error} title="The change was not put back." />
      <QueryView query={report} what="the check">
        {(r) => (
          <>
            {r.runs[0] && (
              <p className="small" role="status">
                Last check: {r.runs[0].status === "done" ? "finished" : r.runs[0].status} {r.runs[0].finished_at ? formatDate(r.runs[0].finished_at) : formatDate(r.runs[0].created_at)}.{" "}
                {(["correct", "fixed", "duplicate", "wrong", "refused"] as const).map((k) => (r.totals[k] ? <Badge key={k} tone={k === "correct" ? "ok" : k === "refused" ? "neutral" : "warn"}>{`${r.totals[k]} ${k === "correct" ? "found right" : k === "refused" ? "not applied" : WORD[k]}`}</Badge> : null))}
              </p>
            )}
            {r.changes.length > 0 ? (
              <DataTable rows={r.changes} columns={columns} rowKey={(c) => c.id} caption="What the check changed" noun="changes" prefsKey="verify-changes" />
            ) : (
              <p className="muted">{r.runs.length ? "The check has changed nothing." : "No check has run on this case yet."}</p>
            )}
          </>
        )}
      </QueryView>
      {asking && <StartVerify caseId={caseId} onClose={() => setAsking(false)} />}
    </section>
  );
}

function StartVerify({ caseId, onClose }: { caseId: number; onClose: () => void }) {
  const estimate = useQuery({ queryKey: ["verify-estimate", caseId], queryFn: () => ep.verifyEstimate(caseId) });
  const start = useWrite(() => ep.startVerify(caseId), () => onClose(), "The check has started");
  const e = estimate.data;
  return (
    <Dialog title="Check every value again" onClose={onClose}>
      <div className="stack">
        <p>
          {e ? (
            <>
              {e.values} values not checked yet, read {e.values_per_reading} at a time ({e.readings} readings) by {e.model} at {e.effort} effort. Estimated cost: about ${e.usd_low}–${e.usd_high}. It
              is an estimate, not a quote.
            </>
          ) : (
            "Working out the estimate…"
          )}
        </p>
        <ErrorNote error={estimate.error ?? start.error} title="The check could not be started." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary" disabled={!e || e.values === 0 || start.isPending} onClick={() => start.mutate(undefined)}>
            Start the check
          </button>
        </div>
      </div>
    </Dialog>
  );
}
