import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import * as ep from "../api/endpoints";
import type { Conflict, ConflictArticle, SuppliedItem } from "../api/types";
import { useAuth } from "../auth";
import { DataTable } from "../components/DataTable";
import { Dash, PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { PageImageByRef } from "../components/PageViewer";
import { copyTone, severityTone } from "../components/StatusBadge";
import { ActionDialog, Badge, Empty, PageLink, QueryView, Section, useWrite } from "../components/ui";
import { copyKindLabel, formatDate, humanise } from "../lib/format";

export const DECISION_LABELS: Record<string, string> = {
  same_item: "Same item (listed twice)",
  two_items: "Two different items",
  ocr_error: "Reading error (OCR)",
  genuine_irregularity: "Genuine irregularity",
};

/** "LOW (original + xerox)" → the rule text the API gives for LOW. */
function ruleFor(severity: string, rules: Record<string, string>): string | null {
  const key = Object.keys(rules).find((k) => severity.toUpperCase().startsWith(k.toUpperCase()));
  return key ? (rules[key] ?? null) : null;
}

export function ConflictsPage() {
  const { caseId } = useCase();
  const conflicts = useQuery({ queryKey: ["conflicts", caseId], queryFn: () => ep.conflicts(caseId) });
  const supplied = useQuery({ queryKey: ["supplied", caseId], queryFn: () => ep.supplied(caseId) });
  return (
    <div>
      <PageHeader
        title="Conflicts"
        sub="The same identifier (a cheque number, for example) on two or more articles. Nothing is merged or deleted by the system: a person records one of four decisions."
      />
      <QueryView query={conflicts} what="the conflicts">
        {(c) => {
          const open = c.seized.filter((x) => !x.decision_recorded);
          const decided = c.seized.filter((x) => x.decision_recorded);
          const openSupplied = c.supplied.filter((x) => !x.decision_recorded);
          const decidedSupplied = c.supplied.filter((x) => x.decision_recorded);
          return (
            <>
              <Section title="How severity is decided">
                {Object.keys(c.severity_rule).length === 0 ? (
                  <Empty>The server returned no severity rule.</Empty>
                ) : (
                  <ul className="plain-list">
                    {Object.entries(c.severity_rule).map(([k, v]) => (
                      <li key={k}>
                        <Badge tone={severityTone(k)}>{k}</Badge> {v}
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              <Section title={`Seized articles: to decide (${open.length})`}>
                {open.length === 0 ? <Empty>No undecided conflict among the seized articles.</Empty> : open.map((x) => <ConflictCard key={`${x.id_kind}|${x.value_norm}`} conflict={x} side="seized" rules={c.severity_rule} decisions={c.decisions} />)}
              </Section>
              <Section title={`Supplied articles: to decide (${openSupplied.length})`}>
                {openSupplied.length === 0 ? (
                  <Empty>No undecided conflict among the supplied articles.</Empty>
                ) : (
                  openSupplied.map((x) => <ConflictCard key={`${x.id_kind}|${x.value_norm}`} conflict={x} side="supplied" rules={c.severity_rule} decisions={c.decisions} supplied={supplied.data ?? []} />)
                )}
              </Section>
              <Section title={`Decided (${decided.length + decidedSupplied.length})`}>
                {decided.length + decidedSupplied.length === 0 ? (
                  <Empty>No conflict has been decided yet.</Empty>
                ) : (
                  <>
                    {decided.map((x) => (
                      <ConflictCard key={`s|${x.id_kind}|${x.value_norm}`} conflict={x} side="seized" rules={c.severity_rule} decisions={c.decisions} />
                    ))}
                    {decidedSupplied.map((x) => (
                      <ConflictCard key={`h|${x.id_kind}|${x.value_norm}`} conflict={x} side="supplied" rules={c.severity_rule} decisions={c.decisions} supplied={supplied.data ?? []} />
                    ))}
                  </>
                )}
              </Section>
            </>
          );
        }}
      </QueryView>
    </div>
  );
}

function ConflictCard({
  conflict,
  side,
  rules,
  decisions,
  supplied = [],
}: {
  conflict: Conflict;
  side: "seized" | "supplied";
  rules: Record<string, string>;
  decisions: string[];
  supplied?: SuppliedItem[];
}) {
  const { caseId } = useCase();
  const { canWrite } = useAuth();
  const [deciding, setDeciding] = useState<string | null>(null);
  const decide = useWrite(
    (a: { decision: string; note: string | null }) => ep.decideConflict(caseId, { side, id_kind: conflict.id_kind, value_norm: conflict.value_norm, decision: a.decision, note: a.note }),
    undefined,
    "Decision recorded",
  );
  const articles = conflict.articles_detail ?? [];
  const rule = ruleFor(conflict.severity, rules);
  const firstTwo = articles.slice(0, 2);
  // Two articles written on ONE page of a memo: that page is shown once (it was shown twice, as if two pages conflicted).
  const [one, two] = firstTwo;
  const onePage = one && two && one.book_id === two.book_id && one.page_ref === two.page_ref ? ([one, two] as const) : null;
  const suppliedItems = supplied.filter((i) => (i.identifiers ?? []).some((d) => d.kind === conflict.id_kind && d.normalised === conflict.value_norm));

  return (
    <article className="card" aria-label={`${humanise(conflict.id_kind)} ${conflict.value_norm}`}>
      <div className="row row-between">
        <h3>
          {humanise(conflict.id_kind)} <code>{conflict.value_norm}</code> on {conflict.articles} {side} articles
        </h3>
        <Badge tone={severityTone(conflict.severity)}>severity: {conflict.severity}</Badge>
      </div>
      <p className="small">Rule: {rule ?? "the server gave no rule text for this severity"}</p>
      {conflict.decision_recorded ? (
        <p>
          <Badge tone="ok">decided: {DECISION_LABELS[conflict.decision_recorded] ?? humanise(conflict.decision_recorded)}</Badge> by {conflict.decided_by ?? "not stated"}
          {conflict.decision_note ? `: ${conflict.decision_note}` : " (no note)"}
        </p>
      ) : (
        <p>
          <Badge tone="pending">to decide</Badge>
        </p>
      )}

      {side === "seized" ? (
        articles.length === 0 ? (
          <Empty>The server returned no article details for this conflict.</Empty>
        ) : (
          <>
            <DataTable<ConflictArticle>
              rows={articles}
              rowKey={(a) => a.seized_item_id}
              caption={`Seized articles carrying ${humanise(conflict.id_kind)} ${conflict.value_norm}`}
              noun="articles"
              plain
              columns={[
                { id: "memo", header: "Memo", value: (a) => a.memo_no },
                { id: "item", header: "Item no.", value: (a) => a.item_no },
                { id: "description", header: "Item, as written", value: (a) => a.description, kind: "wide" },
                { id: "identifier", header: "Identifier as written", value: (a) => a.value_as_written, kind: "mono" },
                { id: "copy", header: "Original or xerox", value: (a) => copyKindLabel(a.copy_kind), cell: (a) => <Badge tone={copyTone(a.copy_kind)}>{copyKindLabel(a.copy_kind)}</Badge> },
                { id: "page", header: "Source page", value: (a) => a.page_ref, kind: "nowrap", cell: (a) => <PageLink caseId={caseId} bookId={a.book_id} page={a.page_ref} fileName={a.file_name} /> },
              ]}
            />
            {onePage ? (
              <>
                {/* two lines of one memo page: the page is shown once, not twice as if it were two pages */}
                <h4>Both articles are written on the same page</h4>
                <p className="muted">
                  The same number stands in two lines of this one page. Read the two lines in the table above: if they are two different papers (for
                  example the same account for two different years), record “Two different items”; if one paper was listed twice, record “Same item”.
                </p>
                <figure>
                  <figcaption>
                    Memo {onePage[0].memo_no}, items {onePage[0].item_no} and {onePage[1].item_no}:{" "}
                    <PageLink caseId={caseId} bookId={onePage[0].book_id} page={onePage[0].page_ref} fileName={onePage[0].file_name} />
                  </figcaption>
                  <PageImageByRef bookId={onePage[0].book_id} filePage={onePage[0].page_ref} compact />
                </figure>
              </>
            ) : (
              <>
                <h4>The two pages side by side</h4>
                <div className="two-pages">
                  {firstTwo.map((a) => (
                    <figure key={a.seized_item_id}>
                      <figcaption>
                        Memo {a.memo_no}, item {a.item_no}: <PageLink caseId={caseId} bookId={a.book_id} page={a.page_ref} fileName={a.file_name} />
                      </figcaption>
                      <PageImageByRef bookId={a.book_id} filePage={a.page_ref} compact />
                    </figure>
                  ))}
                </div>
              </>
            )}
            {articles.length > 2 && <p className="muted small">Images are shown for the first two articles; open the page links in the table for the others.</p>}
          </>
        )
      ) : (
        <>
          <p className="small">
            Where it appears, as the server reports it: <span className="paper-line">{conflict.where_it_appears ?? "not stated"}</span>
          </p>
          {suppliedItems.length === 0 ? (
            <Empty>The supplied articles carrying this identifier could not be listed.</Empty>
          ) : (
            <>
              <DataTable<SuppliedItem>
                rows={suppliedItems}
                rowKey={(a) => a.id}
                caption={`Supplied articles carrying ${humanise(conflict.id_kind)} ${conflict.value_norm}`}
                noun="articles"
                plain
                columns={[
                  { id: "description", header: "Document, as written", value: (a) => a.description, kind: "wide" },
                  { id: "copy", header: "Original or xerox", value: (a) => copyKindLabel(a.copy_kind), cell: (a) => <Badge tone={copyTone(a.copy_kind)}>{copyKindLabel(a.copy_kind)}</Badge> },
                  { id: "page", header: "Source page", value: (a) => a.page_start, kind: "nowrap", cell: (a) => <PageLink caseId={caseId} bookId={a.book_id} page={a.page_start} end={a.page_end} fileName={a.file_name} /> },
                  { id: "received", header: "Received on", value: (a) => a.received_on, kind: "nowrap", cell: (a) => (a.received_on ? formatDate(a.received_on) : <Dash />) },
                ]}
              />
              <h4>The two pages side by side</h4>
              <div className="two-pages">
                {suppliedItems.slice(0, 2).map((a) => (
                  <figure key={a.id}>
                    <figcaption>
                      <PageLink caseId={caseId} bookId={a.book_id} page={a.page_start} fileName={a.file_name} />
                    </figcaption>
                    <PageImageByRef bookId={a.book_id} filePage={a.page_start} compact />
                  </figure>
                ))}
              </div>
            </>
          )}
        </>
      )}

      {canWrite && (
        <div className="row">
          {decisions.map((d) => (
            <button key={d} type="button" className="btn btn-small" onClick={() => setDeciding(d)}>
              {DECISION_LABELS[d] ?? humanise(d)}
            </button>
          ))}
        </div>
      )}
      {deciding && (
        <ActionDialog
          title={`Record the decision: ${DECISION_LABELS[deciding] ?? humanise(deciding)}`}
          noteLabel="Note"
          confirmLabel="Record decision"
          onConfirm={(note) => decide.mutateAsync({ decision: deciding, note })}
          onClose={() => setDeciding(null)}
        >
          <p>
            {humanise(conflict.id_kind)} {conflict.value_norm}: the decision is recorded in your name{conflict.decision_recorded ? " and replaces the earlier decision" : ""}. No article is merged or deleted.
          </p>
        </ActionDialog>
      )}
    </article>
  );
}
