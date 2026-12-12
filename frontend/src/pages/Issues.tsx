import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { Disagreement, Issue } from "../api/types";
import { useAuth } from "../auth";
import { ChooseReading } from "../components/ChooseReading";
import { DataTable, type Column } from "../components/DataTable";
import { Dash, PageHeader, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { PageViewer } from "../components/PageViewer";
import { severityTone } from "../components/StatusBadge";
import { ActionDialog, Badge, Drawer, Empty, Field, PageLink, QueryView, useWrite } from "../components/ui";
import { formatDateTime, humanise, text } from "../lib/format";

type View = "table" | "pages";

interface Group {
  key: string;
  bookId: number | null;
  fileName: string | null;
  filePage: number | null;
  pageId: number | null;
  issues: Issue[];
}

/** One group per book and page, in the order the server returned the issues. */
export function groupIssues(items: Issue[]): Group[] {
  const groups = new Map<string, Group>();
  for (const i of items) {
    const key = `${i.book_id ?? "none"}|${i.page_id ?? "none"}`;
    let g = groups.get(key);
    if (!g) {
      g = { key, bookId: i.book_id, fileName: i.file_name, filePage: i.file_page, pageId: i.page_id, issues: [] };
      groups.set(key, g);
    }
    g.issues.push(i);
  }
  return Array.from(groups.values());
}

export function IssuesPage() {
  const { caseId, caseData } = useCase();
  const [search, setSearch] = useSearchParams();
  const status = search.get("status") ?? "open";
  const kind = search.get("kind") ?? "";
  const bookId = search.get("book") ?? "";
  const view: View = search.get("view") === "pages" ? "pages" : "table";
  const [openId, setOpenId] = useState<number | null>(null);
  const issues = useQuery({
    queryKey: ["issues", caseId, status, kind, bookId],
    queryFn: () => ep.listIssues(caseId, { status, kind: kind || null, book_id: bookId ? Number(bookId) : null }),
  });

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(search);
    if (value) next.set(key, value);
    else next.delete(key);
    setSearch(next, { replace: true });
  }

  return (
    <div>
      <PageHeader
        title="Issues"
        sub="First: what needs a person, because the machine may be wrong (a conflict, a mismatch or a step that failed). After that: findings about the papers themselves, which are for reading and hold nothing back. Click an issue to see the page and settle it."
      />
      <div className="row filters">
        <Field label="Status">
          {(id) => (
            <select id={id} value={status} onChange={(e) => setParam("status", e.target.value === "open" ? "" : e.target.value)}>
              <option value="open">open</option>
              <option value="resolved">resolved</option>
              <option value="rejected">rejected</option>
              <option value="all">all</option>
            </select>
          )}
        </Field>
        <Field label="Kind (with the number open)">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setParam("kind", e.target.value)}>
              <option value="">every kind</option>
              {(issues.data?.open_by_kind ?? []).map((k) => (
                <option key={k.kind} value={k.kind}>
                  {humanise(k.kind)} ({k.n} open{k.needs_person ? ", needs a person" : ""})
                </option>
              ))}
              {kind && !(issues.data?.open_by_kind ?? []).some((k) => k.kind === kind) && <option value={kind}>{humanise(kind)}</option>}
            </select>
          )}
        </Field>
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
      </div>
      <Tabs<View>
        label="How to show the issues"
        active={view}
        onChange={(v) => setParam("view", v === "table" ? "" : v)}
        tabs={[
          { id: "table", label: "As a table", count: issues.data?.items.length },
          { id: "pages", label: "Page by page, with the image" },
        ]}
      />
      <QueryView query={issues} what="the issues" isEmpty={(d) => d.items.length === 0} empty={status === "open" ? "No open issue matches these filters." : "No issue matches these filters."}>
        {(d) => {
          const open = d.items.find((i) => i.id === openId) ?? null;
          return view === "pages" ? (
            <div className="stack">
              {groupIssues(d.items).map((g) => (
                <IssueGroup key={g.key} caseId={caseId} group={g} />
              ))}
            </div>
          ) : (
            <>
              <IssuesTable caseId={caseId} items={d.items} selected={openId} onOpen={setOpenId} />
              {open && (
                <Drawer title={`Issue ${open.id}: ${humanise(open.kind)}`} onClose={() => setOpenId(null)}>
                  <IssueGroup caseId={caseId} group={groupIssues([open])[0] as Group} />
                </Drawer>
              )}
            </>
          );
        }}
      </QueryView>
    </div>
  );
}

function IssuesTable({ caseId, items, selected, onOpen }: { caseId: number; items: Issue[]; selected: number | null; onOpen: (id: number) => void }) {
  const columns: Column<Issue>[] = [
    {
      id: "needs",
      header: "For",
      value: (i) => (i.needs_person ? "a person" : "reading"),
      cell: (i) =>
        i.needs_person === undefined ? null : i.needs_person ? (
          <Badge tone="warn" title={i.policy_why ?? "the machine may be wrong here"}>
            needs a person
          </Badge>
        ) : (
          <Badge tone="neutral" title={i.policy_why ?? "a finding about the papers themselves"}>
            for reading
          </Badge>
        ),
    },
    { id: "severity", header: "Severity", value: (i) => i.severity, cell: (i) => <Badge tone={severityTone(i.severity)}>{i.severity}</Badge> },
    { id: "status", header: "Status", value: (i) => i.status, cell: (i) => <Badge tone={i.status === "open" ? "warn" : i.status === "resolved" ? "ok" : "neutral"}>{i.status}</Badge> },
    { id: "kind", header: "Kind of issue", value: (i) => humanise(i.kind), rowHeader: true, fixed: true },
    { id: "description", header: "What the system found", value: (i) => i.description, kind: "wide", fixed: true },
    {
      id: "page",
      header: "Source page",
      value: (i) => i.file_page,
      kind: "nowrap",
      cell: (i) => (i.file_page != null ? <PageLink caseId={caseId} bookId={i.book_id} page={i.file_page} /> : <span className="muted">page not recorded</span>),
    },
    { id: "file", header: "File", value: (i) => i.file_name },
    { id: "raised", header: "Raised", value: (i) => i.created_at, kind: "nowrap", cell: (i) => formatDateTime(i.created_at) },
    { id: "by", header: "Raised by", value: (i) => i.created_by, hiddenByDefault: true },
    { id: "closed", header: "Closed by", value: (i) => i.resolved_by, cell: (i) => (i.resolved_by ? `${i.resolved_by}, ${formatDateTime(i.resolved_at)}` : <Dash />) },
    { id: "note", header: "Closing note", value: (i) => i.resolution_note, hiddenByDefault: true },
    { id: "id", header: "Issue number", value: (i) => i.id, kind: "mono", align: "right", hiddenByDefault: true },
  ];
  return (
    <DataTable
      rows={items}
      columns={columns}
      rowKey={(i) => i.id}
      caption="Issues of this case"
      noun="issues"
      prefsKey="issues"
      selectedKey={selected}
      onRowClick={(i) => onOpen(i.id)}
      rowClass={(i) => ((i.needs_person ?? i.severity === "high") && i.status === "open" ? "row-flag" : undefined)}
    />
  );
}

function IssueGroup({ caseId, group }: { caseId: number; group: Group }) {
  const [showImage, setShowImage] = useState(group.pageId != null);
  const [hover, setHover] = useState<number | null>(null);
  const hasDis = group.issues.some((i) => i.disagreement_id != null);
  const ocr = useQuery({ queryKey: ["page-ocr", group.pageId], queryFn: () => ep.pageOcr(group.pageId as number), enabled: group.pageId != null && hasDis });
  const boxes = (ocr.data?.disagreements ?? []).map((d) => ({ id: d.id, wordBox: d.word_box, digit: d.is_digit, label: "" }));

  return (
    <section className="card issue-group" aria-label={group.fileName ? `${group.fileName}, ${group.filePage != null ? `file page ${group.filePage}` : "no page"}` : "Issues not tied to a file"}>
      <div className="row row-between">
        <h2>
          {group.fileName ?? "Not tied to a file"}
          {group.fileName ? ", " : " "}
          {group.filePage != null ? <PageLink caseId={caseId} bookId={group.bookId} page={group.filePage} /> : <span className="muted">page not recorded</span>}
        </h2>
        {group.pageId != null && (
          <button type="button" className="btn btn-small" aria-expanded={showImage} onClick={() => setShowImage((s) => !s)}>
            {showImage ? "Hide page image" : "Show page image"}
          </button>
        )}
      </div>
      <div className={showImage && group.pageId != null ? "issue-split" : ""}>
        {showImage && group.pageId != null && (
          <div>
            <PageViewer pageId={group.pageId} filePage={group.filePage} boxes={boxes} activeBoxId={hover} onHoverBox={setHover} compact />
          </div>
        )}
        <div className="stack">
          {group.issues.map((i) => (
            <IssueCard key={i.id} issue={i} disagreement={ocr.data?.disagreements.find((d) => d.id === i.disagreement_id) ?? null} loadingReadings={ocr.isPending && hasDis} onHover={setHover} />
          ))}
        </div>
      </div>
    </section>
  );
}

function IssueCard({
  issue,
  disagreement,
  loadingReadings,
  onHover,
}: {
  issue: Issue;
  disagreement: Disagreement | null;
  loadingReadings: boolean;
  onHover: (id: number | null) => void;
}) {
  const { canWrite } = useAuth();
  const [dialog, setDialog] = useState<"resolved" | "rejected" | "open" | null>(null);
  const decide = useWrite((a: { decision: "resolved" | "rejected" | "open"; note: string | null }) => ep.decideIssue(issue.id, a.decision, a.note), undefined, "Issue updated");
  const details = issue.details && typeof issue.details === "object" && !Array.isArray(issue.details) ? Object.entries(issue.details) : [];

  return (
    <article className="issue" aria-label={`Issue ${issue.id}`}>
      <p className="row">
        <Badge tone={severityTone(issue.severity)}>severity: {issue.severity}</Badge>
        <Badge tone={issue.status === "open" ? "warn" : issue.status === "resolved" ? "ok" : "neutral"}>{issue.status}</Badge>
        <strong>{humanise(issue.kind)}</strong>
        <span className="muted small">
          issue {issue.id} · raised {formatDateTime(issue.created_at)} by {text(issue.created_by)}
        </span>
      </p>
      <p className="paper-line">{issue.description}</p>
      {details.length > 0 && (
        <details>
          <summary>Details recorded with the issue</summary>
          <dl className="facts">
            {details.map(([k, v]) => (
              <div key={k}>
                <dt>{humanise(k)}</dt>
                <dd>{v === null ? "not stated" : typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
      {issue.disagreement_id != null &&
        (disagreement ? (
          <ChooseReading d={disagreement} canWrite={canWrite} onHover={onHover} />
        ) : loadingReadings ? (
          <p className="muted">Loading the two readings…</p>
        ) : (
          <Empty>The two readings of this disagreement could not be loaded.</Empty>
        ))}
      {issue.status !== "open" && (
        <p className="small">
          {issue.status} by {text(issue.resolved_by)} on {formatDateTime(issue.resolved_at)}
          {issue.resolution_note ? `: ${issue.resolution_note}` : " (no note)"}
        </p>
      )}
      {canWrite && (
        <div className="row">
          {issue.status === "open" ? (
            <>
              <button type="button" className="btn btn-small btn-primary" onClick={() => setDialog("resolved")}>
                Resolve
              </button>
              <button type="button" className="btn btn-small btn-danger" onClick={() => setDialog("rejected")}>
                Reject
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-small" onClick={() => setDialog("open")}>
              Reopen
            </button>
          )}
        </div>
      )}
      {dialog && (
        <ActionDialog
          title={dialog === "resolved" ? `Resolve issue ${issue.id}` : dialog === "rejected" ? `Reject issue ${issue.id}` : `Reopen issue ${issue.id}`}
          noteLabel="Note"
          confirmLabel={dialog === "resolved" ? "Resolve" : dialog === "rejected" ? "Reject issue" : "Reopen"}
          danger={dialog === "rejected"}
          onConfirm={(note) => decide.mutateAsync({ decision: dialog, note })}
          onClose={() => setDialog(null)}
        >
          <p>
            {dialog === "resolved"
              ? "The issue is closed as dealt with, in your name."
              : dialog === "rejected"
                ? "The issue is closed as not a real problem, in your name."
                : "The issue goes back to the open queue."}
          </p>
        </ActionDialog>
      )}
    </article>
  );
}
