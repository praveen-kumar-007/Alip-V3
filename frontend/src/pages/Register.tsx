import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { CheckItem, CheckMemo, RegisterItem, RegisterRef, RegisterSummaryRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { DiffView } from "../components/DiffView";
import { Icon } from "../components/icons";
import { Confirmed, Dash, PageHeader, Tabs } from "../components/kit";
import { useCase } from "../components/Layout";
import { copyTone } from "../components/StatusBadge";
import { useToast } from "../components/Toast";
import { ActionDialog, Badge, Drawer, Empty, ErrorNote, PageLink, QueryView, useWrite, type Tone } from "../components/ui";
import { copyKindLabel, formatDate, humanise, text } from "../lib/format";
import { OpenPage } from "./Reconciliation";
import { NearMissesView, useNearMisses } from "./TallyNearMisses";
import { TallyPapers } from "./TallyPapers";
import { POSITION, RulesCheckBar, RulesReport, RulesVerdict, StartCheck, useRulesCheck } from "./TallyRulesCheck";

export const BOTH_PLACES_NOTE = "An item found in both places (the charge sheet bundle and a supplementary file) is counted once. Both references are shown. It is not an error.";

/* ------------------------------------------------------------------ plain words for every position of an article */

/** The five positions an article can be in, in the words a reader uses (user, 7 December 2026: "user can't get which is
 * found or which is probable to confirm"). The legal word "supplied" stays beside "found" where it matters. */
export type TallyState = "found" | "confirm" | "partly" | "mention" | "notfound" | "unchecked";

export const STATES: Record<
  TallyState,
  {
    label: string;
    hint: string;
    tone: Tone;
    icon: "check" | "eye" | "pages" | "alert" | "clock" | "search";
  }
> = {
  found: {
    label: "Found",
    hint: "The paper is in the files (supplied)",
    tone: "ok",
    icon: "check",
  },
  confirm: {
    label: "To confirm",
    hint: "A likely match. A person checks it and decides",
    tone: "warn",
    icon: "eye",
  },
  partly: {
    label: "Partly found",
    hint: "Only part of it is in the files",
    tone: "violet",
    icon: "pages",
  },
  mention: {
    label: "Mention only",
    hint: "Part of Not found: only named in a register, ledger or list; the document itself is not in the files",
    tone: "info",
    icon: "search",
  },
  notfound: {
    label: "Not found",
    hint: "Not in any file uploaded so far (not supplied), mention only included",
    tone: "bad",
    icon: "alert",
  },
  unchecked: {
    label: "Not checked yet",
    hint: "The tally has not looked for it yet",
    tone: "neutral",
    icon: "clock",
  },
};
const STATE_ORDER: TallyState[] = ["confirm", "found", "partly", "mention", "notfound", "unchecked"];

/** The position in plain words. An article not found that the check by the rules (R1-R9) found only NAMED in a list is
 * shown as "Mention only" beside Found and Not found (user, 8 December 2026: "show that also with found and missing on top"). */
export function stateOf(i: Pick<RegisterItem, "tally_status" | "supply_position">, check?: Pick<CheckItem, "check_status"> | null): TallyState {
  if (i.tally_status === "PROBABLE" || i.supply_position === "PROBABLE") return "confirm";
  if (i.supply_position === "SUPPLIED") return "found";
  if (i.supply_position === "PARTLY SUPPLIED") return "partly";
  if (i.supply_position === "NOT SUPPLIED") return check?.check_status === "MENTION_ONLY" ? "mention" : "notfound";
  return "unchecked";
}

const WHERE: Record<string, string> = {
  "IN CHARGE SHEET BUNDLE": "in the charge sheet",
  "IN SUPPLEMENTARY": "in a supplementary file",
  "IN BOTH PLACES": "in both places",
  "NOT FOUND YET": "not found yet",
  "NOT YET TALLIED": "not checked yet",
};
export function whereLabel(where: string): string {
  return WHERE[where] ?? humanise(where);
}
type WhereFilter = "" | "bundle" | "supplementary" | "both" | "none";
function whereKey(where: string): WhereFilter {
  if (where === "IN CHARGE SHEET BUNDLE") return "bundle";
  if (where === "IN SUPPLEMENTARY") return "supplementary";
  if (where === "IN BOTH PLACES") return "both";
  return "none";
}

function score(i: RegisterItem): number | null {
  if (i.similarity == null || i.similarity === "") return null;
  const n = Number(i.similarity);
  return Number.isFinite(n) ? n : null;
}
/** "Not searched yet", "Searched 1 time", "Searched 2 times": how often the check by the rules looked for it. */
export function searchedTimes(n: number): string {
  return n === 0 ? "Not searched by the rules yet" : `Searched ${n} ${n === 1 ? "time" : "times"} by the rules`;
}
function percent(n: number | null): string {
  return n == null ? "" : `${Math.round(n * 100)}% alike`;
}

/** The ordering of memo numbers as people read them: PN-2 before PN-10. */
const collator = new Intl.Collator("en", {
  numeric: true,
  sensitivity: "base",
});

type Tab = "items" | "summary" | "near" | "queue" | "rules";
type Sort = "memo" | "score" | "state";
type View = "list" | "table";
const PAGE = 40;

export function RegisterPage() {
  const { caseId } = useCase();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = asked === "summary" || asked === "queue" || asked === "rules" || asked === "near" ? asked : "items";
  const see = params.get("see") === "papers" ? "papers" : "articles";
  const state = (params.get("state") ?? "") as TallyState | "";
  const q = params.get("q") ?? "";
  const where = (params.get("where") ?? "") as WhereFilter;
  const kind = params.get("kind") ?? "";
  const memo = params.get("memo") ?? "";
  const sort = (params.get("sort") ?? "memo") as Sort;
  const view = (params.get("view") ?? "list") as View;
  const reg = useQuery({
    queryKey: ["register", caseId],
    queryFn: () => ep.register(caseId),
  });
  const papers = useQuery({
    queryKey: ["papers-vs-seizure", caseId],
    queryFn: () => ep.papersVsSeizure(caseId),
  });
  const rules = useRulesCheck(caseId);
  const near = useNearMisses(caseId);
  const checks = useMemo(() => new Map((rules.data?.items ?? []).map((c) => [c.seized_item_id, c])), [rules.data]);
  const canCheck = Boolean(canWrite && rules.data?.can_run && !rules.data?.running);
  const [queued, setQueued] = useState<number | null>(null);
  const retally = useWrite(
    () => ep.retally(caseId),
    (r) => setQueued(r.job_id),
    "Tally queued",
  );
  const [exporting, setExporting] = useState<"docx" | "pdf" | "csv" | null>(null);
  const [exportError, setExportError] = useState<unknown>(null);
  const [open, setOpen] = useState<{ id: number; queue: number[] } | null>(null);
  const [shown, setShown] = useState(PAGE);

  function setParam(changes: Record<string, string>) {
    const p = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) p.set(key, value);
      else p.delete(key);
    }
    setParams(p, { replace: true });
    setShown(PAGE);
  }

  /** The articles the screen shows now, with its filters in words, as a PDF or CSV to keep. */
  function exportSelection(fmt: "pdf" | "csv", items: RegisterItem[], selection: string) {
    setExporting(fmt);
    setExportError(null);
    ep.exportTally(
      caseId,
      fmt,
      items.map((i) => i.seized_item_id),
      selection,
    )
      .then(({ blob, fileName }) => {
        const name = fileName ?? `tally-case-${caseId}.${fmt}`;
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

  function exportFile(fmt: "docx" | "pdf") {
    setExporting(fmt);
    setExportError(null);
    ep.exportNotSupplied(caseId, fmt)
      .then(({ blob, fileName }) => {
        const name = fileName ?? `not-supplied-case-${caseId}.${fmt}`;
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

  return (
    <div className="tally">
      <PageHeader
        title="Seizure tally"
        sub="Read it both ways: every article the police seized and whether its paper is in the files, or every paper in the files and whether a seizure memo lists it. Choose a box to filter; open a line to compare."
        actions={
          <>
            <button type="button" className="btn" disabled={exporting !== null} onClick={() => exportFile("docx")} title="The list of articles not supplied, as a Word file">
              <Icon name="download" /> {exporting === "docx" ? "Preparing…" : "Not supplied list · Word"}
            </button>
            <button type="button" className="btn" disabled={exporting !== null} onClick={() => exportFile("pdf")} title="The list of articles not supplied, as a PDF file">
              <Icon name="download" /> {exporting === "pdf" ? "Preparing…" : "PDF"}
            </button>
          </>
        }
      />
      <ErrorNote error={exportError} title="The export could not be made." />

      <div className="perspective" role="group" aria-label="Read the tally">
        <button type="button" aria-pressed={see === "articles"} onClick={() => setParam({ see: "" })}>
          <span className="perspective-title">Seized articles</span>
          <span className="perspective-sub">{reg.data ? `${reg.data.items.length} in the seizure memos` : "in the seizure memos"} · were they supplied?</span>
        </button>
        <button type="button" aria-pressed={see === "papers"} onClick={() => setParam({ see: "papers" })}>
          <span className="perspective-title">Papers in the files</span>
          <span className="perspective-sub">
            {papers.data ? `${papers.data.documents.length} papers · ${papers.data.totals.in_no_seizure_memo} not in any memo` : "charge sheet and later papers"} · are they in a
            memo?
          </span>
        </button>
      </div>

      {see === "papers" ? (
        <TallyPapers caseId={caseId} params={params} setParam={setParam} />
      ) : (
        <QueryView query={reg} what="the tally">
          {(r) => {
            const counts = Object.fromEntries(STATE_ORDER.map((s) => [s, 0])) as Record<TallyState, number>;
            for (const i of r.items) counts[stateOf(i, checks.get(i.seized_item_id))] += 1;
            const kinds = Array.from(new Set(r.items.map((i) => i.item_kind))).sort();
            const memos = Array.from(new Set(r.items.map((i) => i.memo_no))).sort(collator.compare);
            const filtered = filterItems(r.items, { state, q, where, kind, memo, sort }, checks);
            const openItem = open ? (r.items.find((i) => i.seized_item_id === open.id) ?? null) : null;
            const openAt = open ? open.queue.indexOf(open.id) : -1;
            const filtersOn = Boolean(q || where || kind || memo);
            const openReview = (id: number, list: RegisterItem[]) => setOpen({ id, queue: list.map((i) => i.seized_item_id) });
            return (
              <>
                <div className="tally-cards" role="group" aria-label="Show articles by position">
                  <StateCard
                    label="All articles"
                    hint="Every article in the seizure memos"
                    value={r.items.length}
                    active={state === ""}
                    onClick={() => setParam({ state: "", tab: "" })}
                  />
                  {STATE_ORDER.filter((s) => s !== "unchecked" || counts.unchecked > 0).map((s) => (
                    <StateCard
                      key={s}
                      state={s}
                      label={STATES[s].label}
                      hint={STATES[s].hint}
                      value={s === "notfound" ? counts.notfound + counts.mention : counts[s]}
                      active={state === s}
                      onClick={() => setParam({ state: state === s ? "" : s, tab: "" })}
                    />
                  ))}
                </div>

                <RulesCheckBar caseId={caseId} report={rules.data} onReport={() => setParam({ tab: "rules" })} />

                {near.data && near.data.totals.to_decide > 0 && (
                  <div className="tally-callout tally-near" role="status" aria-label="Near misses to re-verify">
                    <span className="tally-callout-icon" aria-hidden="true">
                      <Icon name="pages" />
                    </span>
                    <div>
                      <strong>
                        {near.data.totals.to_decide} near {near.data.totals.to_decide === 1 ? "miss" : "misses"} on {near.data.totals.articles_to_decide} articles wait for you.
                      </strong>
                      <span className="muted"> Papers that came close to an article, memo by memo. Open the page, compare, then accept or set aside.</span>
                    </div>
                    <button type="button" className="btn btn-primary" onClick={() => setParam({ tab: "near" })}>
                      See near misses
                    </button>
                  </div>
                )}

                {counts.confirm > 0 && canWrite && (
                  <div className="tally-callout" role="status">
                    <span className="tally-callout-icon" aria-hidden="true">
                      <Icon name="eye" />
                    </span>
                    <div>
                      <strong>
                        {counts.confirm} likely {counts.confirm === 1 ? "match waits" : "matches wait"} for your decision.
                      </strong>
                      <span className="muted"> The machine found a paper that looks like the article. Nothing counts as supplied until a person confirms it.</span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => {
                        const list = filterItems(
                          r.items,
                          {
                            state: "confirm",
                            q: "",
                            where: "",
                            kind: "",
                            memo: "",
                            sort: "score",
                          },
                          checks,
                        );
                        setParam({
                          state: "confirm",
                          tab: "",
                          q: "",
                          where: "",
                          kind: "",
                          memo: "",
                          sort: "score",
                        });
                        if (list[0]) openReview(list[0].seized_item_id, list);
                      }}
                    >
                      Start checking
                    </button>
                  </div>
                )}

                <Tabs<Tab>
                  label="Parts of the tally"
                  active={tab}
                  onChange={(t) => setParam({ tab: t === "items" ? "" : t })}
                  tabs={[
                    { id: "items", label: "Articles", count: r.items.length },
                    {
                      id: "summary",
                      label: "By seizure memo",
                      count: r.summary.length,
                    },
                    {
                      id: "near",
                      label: "Near misses",
                      count: near.data?.totals.to_decide ?? 0,
                    },
                    {
                      id: "queue",
                      label: "Waiting to be checked again",
                      count: r.retally_queue.length,
                    },
                    {
                      id: "rules",
                      label: "Rules check report",
                      count: rules.data ? rules.data.totals.items - rules.data.totals.not_checked : 0,
                    },
                  ]}
                />

                {tab === "items" && (
                  <section className="tally-panel" aria-label="Articles">
                    <div className="tally-toolbar">
                      <label className="tally-search">
                        <Icon name="search" />
                        <input
                          type="search"
                          placeholder="Search memo, item or words"
                          value={q}
                          onChange={(e) => setParam({ q: e.target.value })}
                          aria-label="Search the articles"
                        />
                      </label>
                      <select aria-label="Where the paper is" value={where} onChange={(e) => setParam({ where: e.target.value })}>
                        <option value="">Anywhere</option>
                        <option value="bundle">In the charge sheet</option>
                        <option value="supplementary">In a supplementary file</option>
                        <option value="both">In both places</option>
                        <option value="none">Not found yet</option>
                      </select>
                      <select aria-label="Kind of article" value={kind} onChange={(e) => setParam({ kind: e.target.value })}>
                        <option value="">Every kind</option>
                        {kinds.map((k) => (
                          <option key={k} value={k}>
                            {humanise(k)}
                          </option>
                        ))}
                      </select>
                      <select aria-label="Seizure memo" value={memo} onChange={(e) => setParam({ memo: e.target.value })}>
                        <option value="">Every memo</option>
                        {memos.map((m) => (
                          <option key={m} value={m}>
                            Memo {m}
                          </option>
                        ))}
                      </select>
                      <select
                        aria-label="Order"
                        value={sort}
                        onChange={(e) =>
                          setParam({
                            sort: e.target.value === "memo" ? "" : e.target.value,
                          })
                        }
                      >
                        <option value="memo">Memo order</option>
                        <option value="score">Most alike first</option>
                        <option value="state">To confirm first</option>
                      </select>
                      <span className="tally-spacer" />
                      {memo &&
                        rules.data &&
                        (() => {
                          const m = rules.data.memos.find((x) => x.memo_no === memo);
                          return m ? (
                            <span className="small muted">
                              Memo {m.memo_no}: {searchedTimes(m.times_checked)}
                              {m.last_checked_at ? `, last on ${formatDate(m.last_checked_at)}` : ""}
                            </span>
                          ) : null;
                        })()}
                      {memo &&
                        canCheck &&
                        rules.data &&
                        (() => {
                          const m = rules.data.memos.find((x) => x.memo_no === memo);
                          return m ? <StartCheck caseId={caseId} seizureId={m.seizure_id} memoNo={m.memo_no} count={m.to_check} /> : null;
                        })()}
                      <div className="segmented" role="group" aria-label="Show as">
                        <button type="button" aria-pressed={view === "list"} onClick={() => setParam({ view: "" })}>
                          List
                        </button>
                        <button type="button" aria-pressed={view === "table"} onClick={() => setParam({ view: "table" })}>
                          Table
                        </button>
                      </div>
                    </div>
                    <div className="tally-resultline">
                      <span>
                        Showing <strong>{filtered.length}</strong> of {r.items.length} articles
                        {state && (
                          <>
                            {" "}
                            · <Badge tone={STATES[state].tone}>{STATES[state].label}</Badge>
                          </>
                        )}
                      </span>
                      <span className="row row-tight">
                        {(filtersOn || state) && (
                          <button
                            type="button"
                            className="btn btn-small btn-quiet"
                            onClick={() =>
                              setParam({
                                state: "",
                                q: "",
                                where: "",
                                kind: "",
                                memo: "",
                              })
                            }
                          >
                            Clear filters
                          </button>
                        )}
                        {(() => {
                          const selection = [
                            state ? STATES[state].label : "all positions",
                            memo ? `memo ${memo}` : "every memo",
                            kind ? humanise(kind) : "",
                            where ? `where: ${where}` : "",
                            q ? `words: "${q}"` : "",
                          ]
                            .filter(Boolean)
                            .join(" · ");
                          const what = `the ${filtered.length} articles shown (${selection})`;
                          return (
                            <>
                              <button
                                type="button"
                                className="btn btn-small"
                                disabled={exporting !== null || filtered.length === 0}
                                title={`Download ${what} as a PDF`}
                                onClick={() => exportSelection("pdf", filtered, selection)}
                              >
                                <Icon name="download" /> {exporting === "pdf" ? "Preparing…" : `Export ${filtered.length} as PDF`}
                              </button>
                              <button
                                type="button"
                                className="btn btn-small"
                                disabled={exporting !== null || filtered.length === 0}
                                title={`Download ${what} as a CSV file (opens in Excel)`}
                                onClick={() => exportSelection("csv", filtered, selection)}
                              >
                                <Icon name="download" /> {exporting === "csv" ? "Preparing…" : "CSV"}
                              </button>
                            </>
                          );
                        })()}
                      </span>
                    </div>
                    {view === "table" ? (
                      <ItemsTable caseId={caseId} items={filtered} all={r.items.length} checks={checks} selected={open?.id ?? null} onOpen={(id) => openReview(id, filtered)} />
                    ) : filtered.length === 0 ? (
                      <Empty>{r.items.length === 0 ? "No seized article has been read for this case yet." : "No article matches these filters."}</Empty>
                    ) : (
                      <>
                        <ul className="tally-list" aria-label="Seized articles">
                          {filtered.slice(0, shown).map((i) => (
                            <ArticleLine
                              key={i.seized_item_id}
                              caseId={caseId}
                              item={i}
                              check={checks.get(i.seized_item_id)}
                              onOpen={() => openReview(i.seized_item_id, filtered)}
                            />
                          ))}
                        </ul>
                        {filtered.length > shown && (
                          <div className="tally-more">
                            <button type="button" className="btn" onClick={() => setShown((n) => n + PAGE * 2)}>
                              Show more ({filtered.length - shown} left)
                            </button>
                          </div>
                        )}
                      </>
                    )}
                    <p className="muted small tally-foot">
                      {BOTH_PLACES_NOTE} Read the other way round:{" "}
                      <button type="button" className="btn-link" onClick={() => setParam({ see: "papers" })}>
                        every paper in the files and whether a memo lists it
                      </button>
                    </p>
                  </section>
                )}
                {tab === "summary" && (
                  <SummaryTable
                    rows={r.summary}
                    memos={new Map((rules.data?.memos ?? []).map((m) => [m.seizure_id, m]))}
                    onMemo={(m) => setParam({ tab: "", memo: m, state: "" })}
                    check={
                      canCheck
                        ? (s) => (
                            <StartCheck
                              caseId={caseId}
                              seizureId={s.seizure_id}
                              memoNo={s.memo_no}
                              count={rules.data?.memos.find((x) => x.seizure_id === s.seizure_id)?.to_check ?? 0}
                              small
                            />
                          )
                        : undefined
                    }
                  />
                )}
                {tab === "near" && <NearMissesView caseId={caseId} />}
                {tab === "rules" && (
                  <QueryView query={rules} what="the check by the rules">
                    {(rep) => <RulesReport caseId={caseId} report={rep} />}
                  </QueryView>
                )}
                {tab === "queue" && (
                  <>
                    <div className="row row-between">
                      <p className="muted">Open articles are looked for again, for example after a supplementary file arrives. Articles already found are not decided again.</p>
                      {canWrite && (
                        <button type="button" className="btn btn-primary" disabled={retally.isPending} onClick={() => retally.mutate(undefined)}>
                          {retally.isPending ? "Queueing…" : "Run tally again"}
                        </button>
                      )}
                    </div>
                    <ErrorNote error={retally.error} title="The tally was not queued." />
                    {queued !== null && (
                      <p className="notice" role="status">
                        The tally is queued as job {queued}. <Link to={`/cases/${caseId}?tab=jobs#job-${queued}`}>See its progress</Link>
                      </p>
                    )}
                    <DataTable
                      rows={r.retally_queue}
                      rowKey={(x) => x.seized_item_id}
                      caption="Articles waiting to be checked again"
                      noun="articles"
                      empty="No article is waiting."
                      columns={[
                        { id: "memo", header: "Memo", value: (x) => x.memo_no },
                        {
                          id: "item",
                          header: "Item no.",
                          value: (x) => x.item_no_as_written,
                        },
                        {
                          id: "status",
                          header: "Position now",
                          value: (x) => humanise(x.status),
                        },
                      ]}
                    />
                  </>
                )}
                {open && openItem && (
                  <Drawer title={`Memo ${openItem.memo_no} · item ${openItem.item_no}`} onClose={() => setOpen(null)}>
                    {open.queue.length > 1 && openAt >= 0 && (
                      <nav className="tally-stepper" aria-label="Move between articles">
                        <button type="button" className="btn btn-small" disabled={openAt <= 0} onClick={() => setOpen({ ...open, id: open.queue[openAt - 1]! })}>
                          ← Previous
                        </button>
                        <span className="muted small">
                          {openAt + 1} of {open.queue.length}
                        </span>
                        <button
                          type="button"
                          className="btn btn-small"
                          disabled={openAt >= open.queue.length - 1}
                          onClick={() => setOpen({ ...open, id: open.queue[openAt + 1]! })}
                        >
                          Next →
                        </button>
                      </nav>
                    )}
                    <ArticleDetail
                      key={openItem.seized_item_id}
                      caseId={caseId}
                      item={openItem}
                      check={checks.get(openItem.seized_item_id)}
                      onDecided={() => {
                        const next = open.queue[openAt + 1];
                        if (next != null) setOpen({ ...open, id: next });
                      }}
                    />
                  </Drawer>
                )}
              </>
            );
          }}
        </QueryView>
      )}
    </div>
  );
}

export function filterItems(
  items: RegisterItem[],
  f: {
    state: TallyState | "";
    q: string;
    where: WhereFilter;
    kind: string;
    memo: string;
    sort: Sort;
  },
  checks?: Map<number, CheckItem>,
): RegisterItem[] {
  const st = (i: RegisterItem) => stateOf(i, checks?.get(i.seized_item_id));
  const words = f.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const out = items.filter((i) => {
    // "Not found" holds every article not supplied: the ones only mentioned somewhere are part of it (user, 9 Dec 2026)
    if (f.state && st(i) !== f.state && !(f.state === "notfound" && st(i) === "mention")) return false;
    if (f.where && whereKey(i.where_found) !== f.where) return false;
    if (f.kind && i.item_kind !== f.kind) return false;
    if (f.memo && i.memo_no !== f.memo) return false;
    if (words.length) {
      const hay = `memo ${i.memo_no} item ${i.item_no} ${i.written_in_list} ${i.item_kind} ${i.refs.map((r) => r.description ?? "").join(" ")}`.toLowerCase();
      if (!words.every((w) => hay.includes(w))) return false;
    }
    return true;
  });
  const byMemo = (a: RegisterItem, b: RegisterItem) => collator.compare(a.memo_no, b.memo_no) || collator.compare(a.item_no, b.item_no);
  if (f.sort === "score") return out.sort((a, b) => (score(b) ?? -1) - (score(a) ?? -1) || byMemo(a, b));
  if (f.sort === "state") return out.sort((a, b) => STATE_ORDER.indexOf(st(a)) - STATE_ORDER.indexOf(st(b)) || byMemo(a, b));
  return out.sort(byMemo);
}

function StateCard({ state, label, hint, value, active, onClick }: { state?: TallyState; label: string; hint: string; value: number; active: boolean; onClick: () => void }) {
  return (
    <button type="button" className={`tally-card${state ? ` tally-card-${STATES[state].tone}` : ""}`} aria-pressed={active} onClick={onClick}>
      <span className="tally-card-head">
        {state && (
          <span className="tally-dot" aria-hidden="true">
            <Icon name={STATES[state].icon} />
          </span>
        )}
        {label}
      </span>
      <span className="tally-card-value">{value}</span>
      <span className="tally-card-hint">{hint}</span>
    </button>
  );
}

function ArticleLine({ caseId, item, check, onOpen }: { caseId: number; item: RegisterItem; check?: CheckItem; onOpen: () => void }) {
  const s = stateOf(item, check);
  const first = item.refs[0];
  return (
    <li className={`tally-line tally-line-${STATES[s].tone}`}>
      <button type="button" className="tally-line-main" onClick={onOpen} aria-label={`Open memo ${item.memo_no}, item ${item.item_no}: ${STATES[s].label}`}>
        <span className="tally-line-top">
          <Badge tone={STATES[s].tone}>{STATES[s].label}</Badge>
          <span className="tally-line-id">
            Memo {item.memo_no} · item {item.item_no}
          </span>
          <span className="tally-kind">{humanise(item.item_kind)}</span>
          {s === "confirm" && score(item) != null && <span className="tally-score">{percent(score(item))}</span>}
          {check?.check_status && check.check_status !== "FOUND" && check.check_status !== "MENTION_ONLY" && (
            <Badge tone={POSITION[check.check_status].tone}>Rules: {POSITION[check.check_status].label}</Badge>
          )}
        </span>
        <span className="tally-line-text">{item.written_in_list}</span>
      </button>
      <span className="tally-line-meta">
        <span>
          Listed at <PageLink caseId={caseId} bookId={item.listed_book_id} page={item.listed_page} />
        </span>
        {first ? (
          <span>
            {s === "confirm" ? "Likely " : "Found "}
            {whereLabel(item.where_found)}: <PageLink caseId={caseId} bookId={first.book_id} page={first.page_start} end={first.page_end} />
            {item.refs.length > 1 && <span className="muted"> +{item.refs.length - 1} more</span>}
          </span>
        ) : (
          <span className="muted">{s === "unchecked" ? "Not checked yet" : "No paper found yet"}</span>
        )}
        {item.confirmed_by && <Confirmed by={item.confirmed_by} />}
        <span className={check?.times_checked ? "" : "muted"}>{searchedTimes(check?.times_checked ?? 0)}</span>
      </span>
      <Icon name="expand" />
    </li>
  );
}

function ItemsTable({
  caseId,
  items,
  all,
  checks,
  selected,
  onOpen,
}: {
  caseId: number;
  items: RegisterItem[];
  all: number;
  checks: Map<number, CheckItem>;
  selected: number | null;
  onOpen: (id: number) => void;
}) {
  const st = (i: RegisterItem) => STATES[stateOf(i, checks.get(i.seized_item_id))];
  const columns: Column<RegisterItem>[] = [
    {
      id: "state",
      header: "Position",
      value: (i) => st(i).label,
      cell: (i) => <Badge tone={st(i).tone}>{st(i).label}</Badge>,
      fixed: true,
    },
    {
      id: "searched",
      header: "Times searched",
      value: (i) => checks.get(i.seized_item_id)?.times_checked ?? 0,
      align: "right",
    },
    { id: "memo", header: "Memo", value: (i) => i.memo_no, kind: "nowrap" },
    { id: "item", header: "Item no.", value: (i) => i.item_no, kind: "nowrap" },
    {
      id: "written",
      header: "Written in the seizure list",
      value: (i) => i.written_in_list,
      kind: "wide",
      rowHeader: true,
      fixed: true,
      cell: (i) => <span className="paper-cell">{i.written_in_list}</span>,
    },
    { id: "kind", header: "Kind", value: (i) => humanise(i.item_kind) },
    {
      id: "listed",
      header: "Listed at",
      value: (i) => i.listed_page,
      kind: "nowrap",
      cell: (i) => <PageLink caseId={caseId} bookId={i.listed_book_id} page={i.listed_page} />,
    },
    {
      id: "where",
      header: "Where found",
      value: (i) => whereLabel(i.where_found),
    },
    {
      id: "refs",
      header: "Paper at",
      value: (i) => i.refs.map((r) => r.pages ?? "").join(" ") || null,
      cell: (i) =>
        i.refs.length === 0 ? (
          <Dash />
        ) : (
          <ul className="plain-list tight">
            {i.refs.map((r) => (
              <li key={r.handover_item_id} className="nowrap">
                <PageLink caseId={caseId} bookId={r.book_id} page={r.page_start} end={r.page_end} />{" "}
                <span className="muted small">{r.place === "bundle" ? "charge sheet" : "supplementary"}</span>
              </li>
            ))}
          </ul>
        ),
    },
    {
      id: "score",
      header: "Alike",
      value: (i) => score(i),
      align: "right",
      cell: (i) => (score(i) != null ? percent(score(i)) : <Dash />),
    },
    {
      id: "copy",
      header: "Listed as",
      value: (i) => copyKindLabel(i.listed_copy_kind),
      hiddenByDefault: true,
    },
    {
      id: "missing",
      header: "Missing pages",
      value: (i) => i.missing_pages,
      hiddenByDefault: true,
    },
    {
      id: "quantity",
      header: "Quantity",
      value: (i) => i.quantity,
      hiddenByDefault: true,
    },
    {
      id: "amount",
      header: "Amount",
      value: (i) => i.amount,
      align: "right",
      hiddenByDefault: true,
    },
    {
      id: "confirmed",
      header: "Confirmed by",
      value: (i) => i.confirmed_by,
      cell: (i) => (i.confirmed_by ? <Confirmed by={i.confirmed_by} /> : <Dash />),
    },
  ];
  return (
    <DataTable
      rows={items}
      columns={columns}
      rowKey={(i) => i.seized_item_id}
      caption="Seized articles and whether each was found"
      noun="articles"
      prefsKey="tally-v2"
      selectedKey={selected}
      onRowClick={(i) => onOpen(i.seized_item_id)}
      empty={all === 0 ? "No seized article has been read for this case yet." : "No article matches these filters."}
    />
  );
}

function SummaryTable({
  rows,
  memos,
  onMemo,
  check,
}: {
  rows: RegisterSummaryRow[];
  memos: Map<number, CheckMemo>;
  onMemo: (memo: string) => void;
  check?: (s: RegisterSummaryRow) => React.ReactNode;
}) {
  const mention = (s: RegisterSummaryRow) => memos.get(s.seizure_id)?.mention_only ?? 0;
  return (
    <DataTable
      rows={rows}
      rowKey={(s) => s.seizure_id}
      caption="The tally, memo by memo"
      noun="memos"
      empty="No seizure memo has been tallied yet."
      onRowClick={(s) => onMemo(s.memo_no)}
      columns={[
        {
          id: "memo",
          header: "Memo",
          value: (s) => s.memo_no,
          rowHeader: true,
        },
        {
          id: "date",
          header: "Date",
          value: (s) => s.memo_date,
          kind: "nowrap",
          cell: (s) => (s.memo_date ? formatDate(s.memo_date) : <Dash />),
        },
        {
          id: "listed",
          header: "Articles",
          value: (s) => s.listed,
          align: "right",
        },
        {
          id: "supplied",
          header: "Found",
          value: (s) => s.supplied,
          align: "right",
          cell: (s) => <Count n={s.supplied} tone="ok" />,
        },
        {
          id: "probable",
          header: "To confirm",
          value: (s) => s.probable,
          align: "right",
          cell: (s) => <Count n={s.probable} tone="warn" />,
        },
        {
          id: "partly",
          header: "Partly found",
          value: (s) => s.partly,
          align: "right",
          cell: (s) => <Count n={s.partly} tone="violet" />,
        },
        {
          id: "mention",
          header: "Mention only",
          value: (s) => mention(s),
          align: "right",
          cell: (s) => <Count n={mention(s)} tone="info" />,
        },
        {
          id: "not",
          header: "Not found (with mention only)",
          value: (s) => s.not_supplied,
          align: "right",
          cell: (s) => <Count n={s.not_supplied} tone="bad" />,
        },
        {
          id: "untallied",
          header: "Not checked yet",
          value: (s) => s.not_yet_tallied,
          align: "right",
        },
        {
          id: "searched",
          header: "Times searched",
          value: (s) => memos.get(s.seizure_id)?.times_checked ?? 0,
          align: "right",
        },
        {
          id: "last",
          header: "Last searched",
          value: (s) => memos.get(s.seizure_id)?.last_checked_at ?? null,
          kind: "nowrap",
          cell: (s) => {
            const at = memos.get(s.seizure_id)?.last_checked_at;
            return at ? formatDate(at) : <Dash />;
          },
        },
        ...(check
          ? [
              {
                id: "rules",
                header: "Check by the rules",
                value: () => null,
                cell: (s: RegisterSummaryRow) => <span onClick={(e) => e.stopPropagation()}>{check(s)}</span>,
              },
            ]
          : []),
      ]}
    />
  );
}

function Count({ n, tone }: { n: number; tone: Tone }) {
  return n > 0 ? <Badge tone={tone}>{n}</Badge> : <span className="muted">0</span>;
}

type RowDialog = { kind: "reject"; ref: RegisterRef | null } | { kind: "partial" } | { kind: "full" } | null;

/** One article in full: its position in plain words, the memo and the paper side by side, and the decisions. */
function ArticleDetail({ caseId, item, check, onDecided }: { caseId: number; item: RegisterItem; check?: CheckItem; onDecided: () => void }) {
  const { canWrite } = useAuth();
  const [dialog, setDialog] = useState<RowDialog>(null);
  const tallyId = item.tally_id;
  const confirm = useWrite((handoverId: number | null) => ep.confirmMatch(tallyId as number, handoverId), onDecided, "Match confirmed");
  const reject = useWrite((a: { handoverId: number | null; note: string | null }) => ep.rejectMatch(tallyId as number, a.handoverId, a.note), onDecided, "Match rejected");
  const partial = useWrite((missing: string) => ep.setPartial(tallyId as number, missing), undefined, "Marked partly found");
  const s = stateOf(item, check);
  const probable = s === "confirm";
  const sc = score(item);
  const first = item.refs[0];
  const explain = useMemo(() => {
    if (s === "found") return `The paper of this article was found ${whereLabel(item.where_found)}${item.confirmed_by ? `, confirmed by ${item.confirmed_by}` : ""}.`;
    if (s === "confirm")
      return "The machine found a paper that looks like this article. Open both pages, compare the two texts, then confirm or reject. It does not count as supplied until a person confirms it.";
    if (s === "partly") return `Only part of this article is in the files${item.missing_pages ? `: missing ${item.missing_pages}` : ""}.`;
    if (s === "mention")
      return "The check by the rules found this article only NAMED in a register, ledger, report or list. The document itself is not in the files (not supplied).";
    if (s === "notfound") return "No paper of this article was found in the charge sheet or in any supplementary file uploaded so far.";
    return "The tally has not looked for this article yet.";
  }, [s, item.where_found, item.confirmed_by, item.missing_pages]);

  return (
    <article className="tally-detail" aria-label={`Memo ${item.memo_no}, item ${item.item_no}`}>
      <div className={`tally-verdict tally-verdict-${STATES[s].tone}`}>
        <span className="tally-dot" aria-hidden="true">
          <Icon name={STATES[s].icon} />
        </span>
        <div>
          <div className="tally-verdict-title">
            {STATES[s].label}
            {probable && sc != null && <span className="tally-score">{percent(sc)}</span>}
          </div>
          <p>{explain}</p>
        </div>
      </div>

      <div className="tally-compare">
        <section aria-label="In the seizure memo">
          <h3>In the seizure memo</h3>
          <p className="paper-line">{item.written_in_list}</p>
          <dl className="tally-facts">
            <div>
              <dt>Kind</dt>
              <dd>{humanise(item.item_kind)}</dd>
            </div>
            <div>
              <dt>Listed as</dt>
              <dd>
                <Badge tone={copyTone(item.listed_copy_kind)}>{copyKindLabel(item.listed_copy_kind)}</Badge>
              </dd>
            </div>
            {(item.quantity || item.amount || item.pages_stated) && (
              <div>
                <dt>Quantity · amount · pages</dt>
                <dd>
                  {text(item.quantity)} · {text(item.amount)} · {text(item.pages_stated)}
                </dd>
              </div>
            )}
          </dl>
          {item.is_not_specified && <Badge tone="warn">the list says “not specified”</Badge>}
          <OpenPage caseId={caseId} bookId={item.listed_book_id} page={item.listed_page} fileName={item.listed_file} label="Open memo page" />
        </section>
        <section aria-label="The paper in the files">
          <h3>{probable ? "The likely paper" : "The paper in the files"}</h3>
          {first ? (
            <>
              <p className="paper-line">{first.description ?? <span className="muted">not stated</span>}</p>
              <dl className="tally-facts">
                <div>
                  <dt>Where</dt>
                  <dd>{first.place === "bundle" ? "charge sheet" : `supplementary file${first.received_on ? `, received ${formatDate(first.received_on)}` : ""}`}</dd>
                </div>
                <div>
                  <dt>Original or xerox</dt>
                  <dd>
                    <Badge tone={copyTone(first.copy_kind)}>{copyKindLabel(first.copy_kind)}</Badge>
                  </dd>
                </div>
              </dl>
              <OpenPage caseId={caseId} bookId={first.book_id} page={first.page_start} end={first.page_end} fileName={first.file_name} label="Open the paper" />
            </>
          ) : (
            <Empty>
              {s === "unchecked"
                ? "Not checked yet."
                : probable
                  ? "The page of the proposed paper was not recorded. Compare the two texts below."
                  : "Not found yet in the charge sheet or in any supplementary file."}
            </Empty>
          )}
        </section>
      </div>

      {(item.seized_text || item.supplied_text) && (
        <details className="tally-diff" open={probable}>
          <summary>{probable ? "The two texts compared (differences marked)" : "The two texts that were compared"}</summary>
          <DiffView
            leftLabel="Seized: text in the list"
            rightLabel={probable ? "Supplied: text of the proposed match" : "Supplied: text matched"}
            left={item.seized_text}
            right={item.supplied_text}
          />
        </details>
      )}

      {canWrite && tallyId != null && (
        <div className="tally-actions">
          {probable && (
            <>
              <button type="button" className="btn btn-primary btn-wide" disabled={confirm.isPending} onClick={() => confirm.mutate(null)}>
                <Icon name="check" /> Confirm: it is the same thing
              </button>
              <button type="button" className="btn btn-danger btn-wide" onClick={() => setDialog({ kind: "reject", ref: null })}>
                Reject: not the same thing
              </button>
            </>
          )}
          {!probable && s === "found" && (
            <button type="button" className="btn btn-danger" onClick={() => setDialog({ kind: "reject", ref: first ?? null })}>
              Reject this match
            </button>
          )}
          {s === "partly" && (
            <button type="button" className="btn btn-primary" onClick={() => setDialog({ kind: "full" })}>
              <Icon name="check" /> Mark fully found
            </button>
          )}
          {item.refs.length > 0 && s !== "partly" && (
            <button type="button" className="btn" onClick={() => setDialog({ kind: "partial" })}>
              Mark partly found
            </button>
          )}
        </div>
      )}
      <ErrorNote error={confirm.error} title="The match was not confirmed." />

      {item.where_found === "IN BOTH PLACES" && <p className="small muted">Found in both places: counted once, not an error.</p>}

      <RulesVerdict caseId={caseId} check={check} />

      {item.refs.length > 0 && (
        <details className="tally-refs" open={item.refs.length > 1}>
          <summary>Every place it was found ({item.refs.length}) · how it was decided</summary>
          <ul className="tally-ref-list">
            {item.refs.map((ref) => (
              <li key={ref.handover_item_id}>
                <div className="row row-between">
                  <span>
                    <strong>{ref.place === "bundle" ? "Charge sheet" : "Supplementary file"}</strong> ·{" "}
                    <PageLink caseId={caseId} bookId={ref.book_id} page={ref.page_start} end={ref.page_end} />{" "}
                    <Badge tone={copyTone(ref.copy_kind)}>{copyKindLabel(ref.copy_kind)}</Badge>
                  </span>
                  <span className="row row-tight">
                    {ref.result && (
                      <Badge tone={ref.result === "MATCHED" ? "ok" : ref.result === "PROBABLE" ? "warn" : "neutral"}>
                        {ref.result === "MATCHED" ? "matched" : ref.result === "PROBABLE" ? "likely" : humanise(ref.result)}
                      </Badge>
                    )}
                    {canWrite && tallyId != null && ref.result !== "MATCHED" && (
                      <button type="button" className="btn btn-small" disabled={confirm.isPending} onClick={() => confirm.mutate(ref.handover_item_id)}>
                        Confirm this one
                      </button>
                    )}
                    {canWrite && tallyId != null && (
                      <button type="button" className="btn btn-small btn-danger" onClick={() => setDialog({ kind: "reject", ref })}>
                        Reject
                      </button>
                    )}
                  </span>
                </div>
                {ref.file_name && <div className="muted small">{ref.file_name}</div>}
                {ref.description && <div className="paper-cell small">{ref.description}</div>}
                <div className="muted small">
                  {ref.pass_no != null ? `Decided on pass ${ref.pass_no}` : "Pass not recorded"}
                  {ref.matched_on ? `: ${ref.matched_on}` : ""}
                  {ref.similarity != null ? ` · ${percent(Number(ref.similarity))}` : ""}
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}

      {dialog?.kind === "reject" && (
        <ActionDialog
          title={`Reject the match for memo ${item.memo_no}, item ${item.item_no}`}
          noteLabel="Note"
          confirmLabel="Reject match"
          danger
          onConfirm={(note) =>
            reject.mutateAsync({
              handoverId: dialog.ref?.handover_item_id ?? null,
              note,
            })
          }
          onClose={() => setDialog(null)}
        >
          <p>You are saying the paper is not this seized article. The pair is remembered and not proposed again. The rejection is recorded in your name.</p>
          {dialog.ref?.description && <p className="paper-line">{dialog.ref.description}</p>}
        </ActionDialog>
      )}
      {dialog?.kind === "full" && (
        <ActionDialog
          title={`Mark fully found: memo ${item.memo_no}, item ${item.item_no}`}
          confirmLabel="Mark fully found"
          onConfirm={() => confirm.mutateAsync(null)}
          onClose={() => setDialog(null)}
        >
          <p>
            The whole article is in the files: it becomes <strong>Found</strong>, recorded in your name, and the note of what was missing
            {item.missing_pages ? ` (“${item.missing_pages}”)` : ""} is cleared. The earlier position stays in the history.
          </p>
        </ActionDialog>
      )}
      {dialog?.kind === "partial" && (
        <ActionDialog
          title={`Mark partly found: memo ${item.memo_no}, item ${item.item_no}`}
          noteLabel="What is missing (for example “5 of 9 contract notes”, or the pages)"
          noteRequired
          confirmLabel="Mark partly found"
          onConfirm={(note) => partial.mutateAsync(note ?? "")}
          onClose={() => setDialog(null)}
        >
          <p>Only part of this article is in the files. Say exactly what is missing; it is recorded in your name.</p>
        </ActionDialog>
      )}
    </article>
  );
}
