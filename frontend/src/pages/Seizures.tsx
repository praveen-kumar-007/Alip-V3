import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { Identifier, Physical, SeizedItem, SeizureMemo, SuppliedItem } from "../api/types";
import { Corrected } from "../components/Corrected";
import { DataTable, type Column } from "../components/DataTable";
import { Dash, PageHeader, Provenance, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { copyTone } from "../components/StatusBadge";
import { Badge, Field, PageLink, QueryView, Quote } from "../components/ui";
import { copyKindLabel, formatDate, humanise } from "../lib/format";

export const PHYSICAL_NOTE = "A CD, pen drive or floppy is a physical object; its contents are never opened.";

export function CopyKind({ kind, evidence }: { kind: string | null | undefined; evidence: string | null | undefined }) {
  return (
    <span>
      <Badge tone={copyTone(kind)}>{copyKindLabel(kind)}</Badge>
      <span className="cell-sub">
        {evidence ? (
          <>
            decided by the words <Quote>{evidence}</Quote>
          </>
        ) : (
          "no deciding words recorded"
        )}
      </span>
    </span>
  );
}

function identifierText(list: Identifier[] | null): string | null {
  if (!list || list.length === 0) return null;
  return list.map((i) => `${humanise(i.kind)} ${i.as_written ?? ""} ${i.normalised ?? ""}`).join(" ");
}

export function Identifiers({ list }: { list: Identifier[] | null }) {
  if (!list || list.length === 0) return <Dash />;
  return (
    <ul className="plain-list tight">
      {list.map((i, n) => (
        <li key={n}>
          {humanise(i.kind)}: <code>{i.normalised ?? i.as_written ?? "not stated"}</code>
          {i.as_written && i.as_written !== i.normalised && <span className="cell-sub">written “{i.as_written}”</span>}
        </li>
      ))}
    </ul>
  );
}

const PHYSICAL_FIELDS: [keyof Physical, string][] = [
  ["object_type", "Object"],
  ["label_text", "Label text"],
  ["serial_no", "Serial"],
  ["make", "Make"],
  ["capacity", "Capacity"],
  ["seal_or_memo_no", "Seal or memo number"],
  ["colour", "Colour"],
  ["condition", "Condition"],
];

function physicalText(p: Physical | null): string | null {
  if (!p) return null;
  return PHYSICAL_FIELDS.map(([k]) => p[k]).filter(Boolean).join(" ") || null;
}

function PhysicalFields({ p }: { p: Physical | null }) {
  const stated = p ? PHYSICAL_FIELDS.filter(([k]) => p[k]) : [];
  if (!p || stated.length === 0) return <Dash />;
  return (
    <ul className="plain-list tight">
      {stated.map(([k, label]) => (
        <li key={k}>
          {label}: {p[k]}
        </li>
      ))}
    </ul>
  );
}

type Tab = "bymemo" | "items" | "memos" | "supplied";
type ItemRow = SeizedItem & { memo: SeizureMemo };

/** The memo's number: its own if it was read, else the one the Panchnamas part read from the same paper (said so). */
export function memoName(m: SeizureMemo): { name: string; note: string | null } {
  const kind = m.memo_type ?? "Seizure memo";
  if (!m.memo_no.startsWith("[not stated]")) return { name: `${kind} ${m.memo_no}`, note: m.pages_note ?? null };
  const other = m.read_in_parts?.memo_no;
  if (other) return { name: `${kind} ${other}`, note: "number read in the Panchnamas part, from the same paper" };
  return { name: `${kind} on file page ${m.start_page ?? m.page_ref ?? "not recorded"}`, note: "no memo number was read on this paper" };
}

/** One seizure memo with everything seized under it: the list a person reads memo by memo. */
function MemoBlock({ caseId, memo }: { caseId: number; memo: SeizureMemo }) {
  const { name, note } = memoName(memo);
  const date = memo.memo_date ?? memo.read_in_parts?.memo_date ?? null;
  const place = memo.place ?? memo.read_in_parts?.place ?? null;
  const from = memo.seized_from_as_written ?? memo.read_in_parts?.source_person ?? null;
  return (
    <article className="card" aria-label={name}>
      <div className="card-head">
        <h3>
          {name}{" "}
          <Badge tone="info">
            {memo.items.filter((i) => !i.parent_item_id).length} item{memo.items.filter((i) => !i.parent_item_id).length === 1 ? "" : "s"}
          </Badge>
          {memo.items.some((i) => i.parent_item_id) && (
            <>
              {" "}
              <span className="muted small">and {memo.items.filter((i) => i.parent_item_id).length} papers inside them</span>
            </>
          )}
        </h3>
        <PageLink caseId={caseId} bookId={memo.book_id} page={memo.start_page ?? memo.page_ref} end={memo.end_page ?? undefined} fileName={memo.file_name} />
      </div>
      {note && <p className="muted small">{note}</p>}
      <dl className="facts facts-inline">
        <div>
          <dt>Date</dt>
          <dd>{date ? formatDate(date) : memo.memo_date_as_written ?? "not read"}</dd>
        </div>
        <div>
          <dt>Place</dt>
          <dd>{place ? <Corrected canonical={memo.place ? memo.canonical?.place : null} written={place} /> : "not read"}</dd>
        </div>
        <div>
          <dt>Seized from</dt>
          <dd>{from ? <Corrected canonical={memo.seized_from_as_written ? memo.canonical?.seized_from_as_written : null} written={from} /> : "not read"}</dd>
        </div>
      </dl>
      {memo.items.length === 0 ? (
        <p className="muted">No item was read under this memo. Open the page to check whether anything was seized.</p>
      ) : (
        <div className="table-wrap">
          <table className="table table-dense">
            <thead>
              <tr>
                <th scope="col">Item no.</th>
                <th scope="col">Item, as written in the memo</th>
                <th scope="col">Kind</th>
                <th scope="col">Original or xerox</th>
                <th scope="col">Bank</th>
                <th scope="col">Period</th>
                <th scope="col">Pages stated</th>
                <th scope="col">Numbers on it</th>
                <th scope="col">Where it is written</th>
              </tr>
            </thead>
            <tbody>
              {memo.items.map((i, n) => (
                <Fragment key={i.id}>
                {i.details?.list_heading && i.details.list_heading !== memo.items[n - 1]?.details?.list_heading && (
                  <tr className="row-group">
                    <td colSpan={9}>
                      <strong>{i.details.list_heading}</strong>
                      <span className="muted small"> · this memo lists each person's articles apart, each list numbered from 1</span>
                    </td>
                  </tr>
                )}
                <tr>
                  <td className="nowrap">
                    {i.parent_item_id ? "↳ " : ""}
                    {i.item_no_as_written || <Dash />}
                  </td>
                  <td>
                    {i.parent_item_id && <span className="muted small">inside the article above · </span>}
                    <span className="paper-cell">{i.description}</span>
                  </td>
                  <td>{i.kind_name}</td>
                  <td>
                    <Badge tone={copyTone(i.copy_kind)}>{copyKindLabel(i.copy_kind)}</Badge>
                  </td>
                  <td>{i.details?.bank ?? <Dash />}</td>
                  <td className="nowrap">
                    {i.details?.period_from && i.details.period_to ? `${formatDate(i.details.period_from)} to ${formatDate(i.details.period_to)}` : <Dash />}
                  </td>
                  <td className="nowrap">
                    {i.details?.pages != null ? (
                      <>
                        {i.details.pages}
                        {i.details.pages_as_written && <span className="cell-sub">written “{i.details.pages_as_written}”</span>}
                      </>
                    ) : (
                      <Dash />
                    )}
                  </td>
                  <td>
                    <Identifiers list={i.identifiers} />
                  </td>
                  <td className="nowrap">
                    <PageLink caseId={caseId} bookId={i.book_id} page={i.page_ref} fileName={memo.file_name} />
                  </td>
                </tr>
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </article>
  );
}

export function SeizuresPage() {
  const { caseId } = useCase();
  const [params, setParams] = useSearchParams();
  const memos = useQuery({ queryKey: ["seizures", caseId], queryFn: () => ep.seizures(caseId) });
  const supplied = useQuery({ queryKey: ["supplied", caseId], queryFn: () => ep.supplied(caseId) });
  const asked = params.get("tab");
  const tab: Tab = asked === "memos" || asked === "supplied" || asked === "items" ? asked : params.get("memo") ? "items" : "bymemo";
  const memoFilter = params.get("memo") ?? "";

  function setParam(key: string, value: string) {
    const p = new URLSearchParams(params);
    if (value) p.set(key, value);
    else p.delete(key);
    setParams(p, { replace: true });
  }

  const items: ItemRow[] = (memos.data ?? []).flatMap((m) => m.items.map((i) => ({ ...i, memo: m })));

  const itemColumns: Column<ItemRow>[] = [
    { id: "memo", header: "Memo", value: (i) => i.memo.memo_no, kind: "nowrap" },
    { id: "no", header: "Item no.", value: (i) => i.item_no_as_written, kind: "nowrap", fixed: true },
    { id: "list", header: "List in the memo", value: (i) => i.details?.list_heading ?? null, hiddenByDefault: !items.some((i) => i.details?.list_heading) },
    {
      id: "description",
      header: "Item, as written in the list",
      value: (i) => i.description,
      kind: "wide",
      rowHeader: true,
      fixed: true,
      cell: (i) => (
        <span className="paper-cell">
          {i.description}
          {i.is_not_specified && (
            <span className="cell-sub">
              <Badge tone="warn">the list says “not specified”</Badge>
            </span>
          )}
        </span>
      ),
    },
    {
      id: "kind",
      header: "Kind",
      kind: "medium",
      value: (i) => i.kind_name,
    },
    { id: "copy", header: "Original or xerox", kind: "medium", value: (i) => copyKindLabel(i.copy_kind), cell: (i) => <CopyKind kind={i.copy_kind} evidence={i.copy_kind_evidence} /> },
    { id: "quantity", header: "Quantity", value: (i) => i.quantity },
    { id: "date", header: "Date on the item", value: (i) => i.item_date, kind: "nowrap", cell: (i) => (i.item_date ? formatDate(i.item_date) : <Dash />) },
    { id: "amount", header: "Amount", value: (i) => i.amount, align: "right" },
    { id: "pages", header: "Pages stated", value: (i) => i.pages_stated },
    { id: "identifiers", header: "Numbers on it", kind: "medium", value: (i) => identifierText(i.identifiers), cell: (i) => <Identifiers list={i.identifiers} /> },
    { id: "physical", header: "Physical object", kind: "medium", value: (i) => physicalText(i.physical), cell: (i) => <PhysicalFields p={i.physical} />, hiddenByDefault: !items.some((i) => i.physical) },
    { id: "page", header: "Source page", value: (i) => i.page_ref, kind: "nowrap", cell: (i) => <PageLink caseId={caseId} bookId={i.book_id} page={i.page_ref} /> },
    { id: "source", header: "Read by / confirmed", value: (i) => i.created_by, cell: (i) => <Provenance by={i.created_by} confirmedBy={i.confirmed_by} /> },
  ];

  const memoColumns: Column<SeizureMemo>[] = [
    { id: "memo", header: "Memo number", value: (m) => m.memo_no, rowHeader: true, fixed: true },
    {
      id: "date",
      header: "Date",
      value: (m) => m.memo_date,
      kind: "nowrap",
      cell: (m) =>
        m.memo_date || m.memo_date_as_written ? (
          <>
            {m.memo_date ? formatDate(m.memo_date) : <Dash />}
            {m.memo_date_as_written && <span className="cell-sub">written “{m.memo_date_as_written}”</span>}
          </>
        ) : (
          <Dash />
        ),
    },
    { id: "place", header: "Place", value: (m) => m.canonical?.place ?? m.place, cell: (m) => (m.place ? <Corrected canonical={m.canonical?.place} written={m.place} /> : <Dash />) },
    {
      id: "from",
      header: "Seized from",
      value: (m) => m.canonical?.seized_from_as_written ?? m.seized_from_as_written,
      kind: "wide",
      cell: (m) => (m.seized_from_as_written ? <Corrected canonical={m.canonical?.seized_from_as_written} written={m.seized_from_as_written} /> : <Dash />),
    },
    { id: "agency", header: "Other agency", value: (m) => m.by_other_agency },
    { id: "io", header: "Officer", value: (m) => m.io_name, hiddenByDefault: true },
    { id: "reports", header: "Reports", value: (m) => m.reports.map((r) => `${r.label} (${humanise(r.relation).toLowerCase()})`).join("; ") || null },
    {
      id: "items",
      header: "Items",
      value: (m) => m.items.length,
      align: "right",
      cell: (m) => (
        <button type="button" className="btn btn-small btn-quiet" onClick={() => setParams({ tab: "items", memo: m.memo_no }, { replace: true })}>
          {m.items.length} item{m.items.length === 1 ? "" : "s"}
        </button>
      ),
    },
    {
      id: "page",
      header: "Source page",
      value: (m) => m.page_ref,
      kind: "nowrap",
      cell: (m) => (
        <>
          <PageLink caseId={caseId} bookId={m.book_id} page={m.page_ref} fileName={m.file_name} />
          {m.source_code && <span className="cell-sub">in part {m.source_code}</span>}
        </>
      ),
    },
    { id: "words", header: "Words on the page", value: (m) => m.evidence_text, kind: "wide", cell: (m) => (m.evidence_text ? <Quote>{m.evidence_text}</Quote> : <Dash />), hiddenByDefault: true },
    { id: "source", header: "Read by / confirmed", value: (m) => m.created_by, cell: (m) => <Provenance by={m.created_by} confirmedBy={m.confirmed_by} /> },
  ];

  const suppliedColumns: Column<SuppliedItem>[] = [
    { id: "description", header: "Document, as written", value: (s) => s.description, kind: "wide", rowHeader: true, fixed: true, cell: (s) => (s.description ? <span className="paper-cell">{s.description}</span> : <Dash />) },
    {
      id: "kind",
      header: "Kind",
      kind: "medium",
      value: (s) => s.kind_name,
    },
    { id: "copy", header: "Original or xerox", kind: "medium", value: (s) => copyKindLabel(s.copy_kind), cell: (s) => <CopyKind kind={s.copy_kind} evidence={s.copy_kind_evidence} /> },
    { id: "identifiers", header: "Numbers on it", kind: "medium", value: (s) => identifierText(s.identifiers), cell: (s) => <Identifiers list={s.identifiers} /> },
    { id: "page", header: "Source page", value: (s) => s.page_start, kind: "nowrap", cell: (s) => <PageLink caseId={caseId} bookId={s.book_id} page={s.page_start} end={s.page_end} fileName={s.file_name} /> },
    {
      id: "where",
      header: "Where it came from",
      value: (s) => (s.mode === "in_chargesheet_bundle" ? "In the charge sheet bundle" : `Supplied later (${humanise(s.mode)})`),
    },
    {
      id: "received",
      header: "Received on",
      value: (s) => s.received_on,
      kind: "nowrap",
      cell: (s) => (s.mode === "in_chargesheet_bundle" ? <span className="muted">with the charge sheet</span> : s.received_on ? formatDate(s.received_on) : <Dash />),
    },
    { id: "listed", header: "In the seizure list?", value: (s) => (s.unlisted ? "supplied but not listed" : null), cell: (s) => (s.unlisted ? <Badge tone="warn">supplied but not listed</Badge> : <Dash />) },
  ];

  return (
    <div>
      <PageHeader
        title="Seizure list"
        sub="The seizure memos and their items exactly as written in the charge sheet. The list is read from the charge sheet; it is not uploaded separately."
      />
      <p className="notice">{PHYSICAL_NOTE} Such an object is matched on its label text, make, capacity and serial only.</p>
      <Tabs<Tab>
        label="Seizure list"
        active={tab}
        onChange={(t) => setParams(t === "bymemo" ? {} : { tab: t }, { replace: true })}
        tabs={[
          { id: "bymemo", label: "Memo by memo", count: memos.data?.length },
          { id: "items", label: "All seized items", count: memos.data ? items.length : undefined },
          { id: "memos", label: "Seizure memos", count: memos.data?.length },
          { id: "supplied", label: "What the police supplied", count: supplied.data?.length },
        ]}
      />
      {tab === "bymemo" && (
        <QueryView query={memos} what="the seizure list" isEmpty={(d) => d.length === 0} empty="No seizure memo has been read for this case yet.">
          {(list) => (
            <>
              <p className="muted">
                Every seizure memo in the order of the papers, each with the articles and documents seized under it, as written. {list.length} memo
                {list.length === 1 ? "" : "s"}, {items.length} item{items.length === 1 ? "" : "s"}. A machine read these; nobody has confirmed them yet unless a row says so.
              </p>
              {list.map((m) => (
                <MemoBlock key={m.id} caseId={caseId} memo={m} />
              ))}
            </>
          )}
        </QueryView>
      )}
      {tab === "items" && (
        <QueryView query={memos} what="the seizure list">
          {(list) => (
            <DataTable
              rows={memoFilter ? items.filter((i) => i.memo.memo_no === memoFilter) : items}
              columns={itemColumns}
              rowKey={(i) => i.id}
              caption="Seized items, as written in the seizure memos"
              noun="items"
              prefsKey="seized-items"
              empty={list.length === 0 ? "No seizure memo has been read for this case yet. The list appears after processing continues past review." : "No item was read under this memo."}
              toolbar={
                <Field label="Memo">
                  {(id) => (
                    <select id={id} value={memoFilter} onChange={(e) => setParam("memo", e.target.value)}>
                      <option value="">every memo</option>
                      {list.map((m) => (
                        <option key={m.id} value={m.memo_no}>
                          {m.memo_no} ({m.items.length})
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              }
            />
          )}
        </QueryView>
      )}
      {tab === "memos" && (
        <QueryView query={memos} what="the seizure memos">
          {(list) => (
            <DataTable
              rows={list}
              columns={memoColumns}
              rowKey={(m) => m.id}
              caption="Seizure memos read from the charge sheet"
              noun="memos"
              prefsKey="seizure-memos"
              empty="No seizure memo has been read for this case yet. The list appears after processing continues past review."
            />
          )}
        </QueryView>
      )}
      {tab === "supplied" && (
        <>
          <p className="muted">Documents found inside the charge sheet bundle and in each supplementary file. The comparison with the seizure list is on the Tally screen.</p>
          <QueryView query={supplied} what="the supplied items">
            {(list) => (
              <DataTable rows={list} columns={suppliedColumns} rowKey={(s) => s.id} caption="Documents the police supplied" noun="documents" prefsKey="supplied-items" empty="No supplied item has been read yet." />
            )}
          </QueryView>
        </>
      )}
    </div>
  );
}
