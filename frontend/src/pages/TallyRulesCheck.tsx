import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { CheckItem, CheckMethod, CheckPlace, CheckPosition, SeizureCheckReport } from "../api/types";
import { useAuth } from "../auth";
import { DataTable } from "../components/DataTable";
import { Icon } from "../components/icons";
import { ActionDialog, Badge, Empty, PageLink, useWrite, type Tone } from "../components/ui";
import { formatDate } from "../lib/format";

/* The seizure item check by the office's rules R1-R9 (D-44, 7 December 2026). Every article that is not found is looked
 * for again in the actual documents; the language model reads the likely pages at high effort and exact rules verify
 * what it found. Positions: Found / Mention only / Not found / Needs a person. */

export const POSITION: Record<CheckPosition, { label: string; hint: string; tone: Tone }> = {
  FOUND: { label: "Found", hint: "The document itself is in the files and its identity fields agree", tone: "ok" },
  MENTION_ONLY: { label: "Mention only", hint: "Part of Not found: only named in a register, ledger, report or list; the document itself is absent", tone: "violet" },
  NOT_FOUND: { label: "Not found", hint: "Not supplied: no document agrees (mention only included)", tone: "bad" },
  NEEDS_PERSON: { label: "Needs a person", hint: "A date, digit or page is doubtful: a person decides", tone: "warn" },
  NOT_CHECKED: { label: "Not checked yet", hint: "Not yet checked by the rules", tone: "neutral" },
};
const ORDER: CheckPosition[] = ["FOUND", "MENTION_ONLY", "NOT_FOUND", "NEEDS_PERSON", "NOT_CHECKED"];

export function useRulesCheck(caseId: number) {
  return useQuery({
    queryKey: ["seizure-check", caseId],
    queryFn: () => ep.seizureCheck(caseId),
    refetchInterval: (q) => (q.state.data?.running ? 15000 : false),
  });
}

/** The button: the whole case, or one memo. The person chooses how, sees the estimate, and says yes: a run is paid. */
export function StartCheck({ caseId, seizureId, memoNo, count, small }: { caseId: number; seizureId: number | null; memoNo?: string; count: number; small?: boolean }) {
  const [asking, setAsking] = useState(false);
  const [method, setMethod] = useState<CheckMethod>("gathered");
  const start = useWrite(() => ep.startSeizureCheck(caseId, seizureId, method), undefined, "The check is queued");
  const estimate = useQuery({
    queryKey: ["seizure-check-estimate", caseId, seizureId, method],
    queryFn: () => ep.seizureCheckEstimate(caseId, seizureId, method),
    enabled: asking,
  });
  const what = seizureId == null ? "every seizure memo" : `memo ${memoNo ?? seizureId}`;
  const e = estimate.data;
  const choice = (id: CheckMethod, title: string, text: string) => (
    <label className="check check-choice">
      <input type="radio" name={`check-how-${seizureId ?? "all"}`} checked={method === id} onChange={() => setMethod(id)} />
      <span>
        <strong>{title}</strong>
        <span className="cell-sub">{text}</span>
      </span>
    </label>
  );
  return (
    <>
      <button
        type="button"
        className={`btn ${small ? "btn-small" : "btn-primary"}`}
        disabled={count === 0 || start.isPending}
        title={count === 0 ? "Every article here is already found" : `ALIP gathers the pages and Claude Opus decides, for the ${count} articles of ${what} that are not found`}
        onClick={() => setAsking(true)}
      >
        <Icon name="search" /> {seizureId == null ? `Check all not found (${count})` : small ? `Check (${count})` : `Check memo ${memoNo} (${count})`}
      </button>
      {asking && (
        <ActionDialog
          title={seizureId == null ? "Search again: every article that is not found" : `Search again: memo ${memoNo}, articles not found`}
          confirmLabel={`Start: ${count} ${count === 1 ? "article" : "articles"}`}
          onConfirm={() => start.mutateAsync(undefined)}
          onClose={() => setAsking(false)}
        >
          <p>
            The <strong>{count}</strong> {count === 1 ? "article" : "articles"} of {what} that are not found (not found, rejected, or waiting as a likely
            match) are looked for again by <strong>Claude Opus at high effort</strong>, by the office's rules R1 to R9, <strong>five articles of one memo at a time</strong>.
            Articles already found are not touched.
          </p>
          <fieldset className="fieldset-plain stack">
            <legend>How to search</legend>
            {choice("gathered", "ALIP gathers, Claude decides (recommended)", "ALIP gathers the pages by its loosened rules. Claude reads them, may ask for any other paper of the case, and decides.")}
            {choice("full_read", "Claude reads every page", "Slower and dearer. For what is still not found after the first way.")}
          </fieldset>
          <ul className="plain-list small">
            {method === "gathered" ? (
              <>
                <li>
                  Step 1: ALIP gathers about {e?.pages_per_article ?? 90} pages for each article{e?.pages_in_case ? ` out of ${e.pages_in_case.toLocaleString("en-IN")}` : ""}. It
                  decides nothing.
                </li>
                <li>
                  Step 2: Opus reads the pages of five articles together{e ? ` (${e.readings} ${e.readings === 1 ? "reading" : "readings"})` : ""}, with the list of all papers of the
                  case, and asks for any paper that is missing.
                </li>
                <li>Step 3: each article with a likely place is read again by itself, with the scans, and given Found, Mention only, Not found or Needs a person.</li>
              </>
            ) : (
              <>
                <li>
                  Step 1: Opus reads all the pages{e?.parts ? ` (about ${e.case_tokens.toLocaleString("en-IN")} tokens, in ${e.parts} parts)` : ""} for every five articles
                  {e ? ` (${e.readings} readings)` : ""} and lists where each article is, where it is only mentioned, and the near misses.
                </li>
                <li>Step 2: each article with places is read again with those pages and their scans, and given Found, Mention only, Not found or Needs a person.</li>
              </>
            )}
            <li>Only proof is checked afterwards: the quoted words must be on the page cited. A paper you rejected for an article is never accepted for it.</li>
            <li>
              Paid model calls.{" "}
              {e ? (
                <strong>
                  Estimated cost: about ${e.usd_low}–${e.usd_high}
                </strong>
              ) : (
                "Working out the estimate…"
              )}
              . It is an estimate, not a quote.{" "}
              {method === "gathered" ? "The readings go at half price, in a queue: usually done within an hour or two, at most 24 hours for each step." : e ? `Time: about ${e.readings} readings of ${e.minutes_per_reading} minutes each, then the second reading.` : ""}
            </li>
          </ul>
        </ActionDialog>
      )}
    </>
  );
}

/** The panel at the top of the tally: where the rules check stands, and the button for the whole case. */
export function RulesCheckBar({ caseId, report, onReport }: { caseId: number; report: SeizureCheckReport | undefined; onReport: () => void }) {
  const { canWrite } = useAuth();
  if (!report) return null;
  const r = report.running;
  const last = report.runs.find((x) => x.status === "done" || x.status === "failed");
  return (
    <div className="tally-callout tally-rules" role="status" aria-label="Check by the office's rules">
      <span className="tally-callout-icon" aria-hidden="true">
        <Icon name="search" />
      </span>
      <div>
        <strong>ALIP gathers, Claude Opus decides (high effort), rules R1–R9</strong>
        {r ? (
          <span className="muted">
            {" "}
            Checking {r.items} {r.items === 1 ? "article" : "articles"}
            {r.memo_no ? ` of memo ${r.memo_no}` : ""} now ({r.status}), started by {r.started_by}. Results appear here by themselves.
            {r.job_id != null && (
              <>
                {" "}
                <Link to={`/cases/${caseId}?tab=jobs#job-${r.job_id}`}>See its progress</Link>
              </>
            )}
          </span>
        ) : (
          <span className="muted">
            {" "}
            {report.totals.found} of {report.totals.items} found ({report.totals.percent_found}%) · {report.totals.not_found + report.totals.mention_only} not found (of which {report.totals.mention_only} mention only) ·{" "}
            {report.totals.needs_person} need a person · {report.totals.not_checked} not checked yet · {report.totals.checks_run}{" "}
            {report.totals.checks_run === 1 ? "check" : "checks"} run so far.
            {last && ` Last check: ${formatDate(last.finished_at ?? last.created_at)}${last.status === "failed" ? " (failed)" : ""}.`}
            {!report.can_run && " The language model is switched off on this server, so no check can run."}
          </span>
        )}
      </div>
      <div className="row row-tight">
        <button type="button" className="btn" onClick={onReport}>
          Report
        </button>
        {canWrite && report.can_run && !r && <StartCheck caseId={caseId} seizureId={null} count={report.to_check} />}
      </div>
    </div>
  );
}

function Place({ caseId, p, children }: { caseId: number; p: CheckPlace; children?: React.ReactNode }) {
  return (
    <li>
      <div className="row row-between">
        <span>
          <strong>{p.place === "supplementary" ? "Supplementary file" : "Charge sheet"}</strong> ·{" "}
          <PageLink caseId={caseId} bookId={p.book_id} page={p.page} end={p.last_page && p.last_page !== p.page ? p.last_page : undefined} />
          {p.date_as_written ? <span className="muted small"> · dated {p.date_as_written}</span> : null}
        </span>
        {children}
      </div>
      {p.file_name && <div className="muted small">{p.file_name}</div>}
      <div className="paper-cell small">“{p.quote}”</div>
      {p.verified && <div className="small">Checked: {p.verified}</div>}
      {p.reason && <div className="small">Why not: {p.reason}</div>}
      {p.what && <div className="small muted">{p.what}</div>}
    </li>
  );
}

/** Accept a near miss (the article is found, in the person's name) or set it aside, from the article's own panel. */
function NearMissDecision({ caseId, checkId, index, near, memoNo, itemNo }: { caseId: number; checkId: number; index: number; near: CheckPlace; memoNo: string; itemNo: string }) {
  const { canWrite } = useAuth();
  const [asking, setAsking] = useState<"accept" | "aside" | null>(null);
  const decide = useWrite((a: { accept: boolean; note: string | null }) => ep.decideNearMiss(caseId, { check_id: checkId, index, accept: a.accept, note: a.note }), undefined,
    "Decision recorded");
  if (near.decision) {
    return (
      <Badge tone={near.decision.result === "accepted" ? "ok" : "neutral"}>
        {near.decision.result === "accepted" ? "Accepted" : "Set aside"} by {near.decision.by}
      </Badge>
    );
  }
  if (!canWrite) return null;
  return (
    <span className="row row-tight">
      <button type="button" className="btn btn-small btn-primary" onClick={() => setAsking("accept")}>
        <Icon name="check" /> Accept: it is this article
      </button>
      <button type="button" className="btn btn-small" onClick={() => setAsking("aside")}>
        Not it
      </button>
      {asking && (
        <ActionDialog
          title={asking === "accept" ? `Accept: memo ${memoNo}, item ${itemNo} is on file p. ${near.page}` : `Not it: memo ${memoNo}, item ${itemNo}, file p. ${near.page}`}
          noteLabel={asking === "accept" ? "What you checked (optional)" : "Why it is not this article (optional)"}
          confirmLabel={asking === "accept" ? "Accept as found" : "Set aside"}
          onConfirm={(note) => decide.mutateAsync({ accept: asking === "accept", note })}
          onClose={() => setAsking(null)}
        >
          {asking === "accept" ? (
            <p>
              You have looked at the page and it <strong>is</strong> this article. The article becomes <strong>Found</strong>, with this page as its paper, recorded in your
              name. This also works for a paper rejected earlier: your new decision is recorded beside the old one.
            </p>
          ) : (
            <p>This paper is not the article. It stays on record as set aside, in your name.</p>
          )}
          <p className="paper-line">{near.quote}</p>
        </ActionDialog>
      )}
    </span>
  );
}

/** One article's result under the rules, for the article's side panel. */
export function RulesVerdict({ caseId, check }: { caseId: number; check: CheckItem | undefined }) {
  if (!check) return null;
  const pos = POSITION[check.position];
  const checked = check.check_status != null;
  return (
    <section className="tally-rules-verdict" aria-label="Check by the office's rules">
      <h3>
        Check by the rules R1–R9 <Badge tone={pos.tone}>{pos.label}</Badge>
        {check.undated && <Badge tone="info">document undated</Badge>}
        {check.memo_date_not_stated && check.position === "FOUND" && <Badge tone="info">memo date not stated</Badge>}
        {check.ocr_uncertain && <Badge tone="warn">OCR-uncertain</Badge>}
      </h3>
      <p className="small">
        <strong>{check.times_checked === 0 ? "Not searched by the rules yet" : `Searched ${check.times_checked} ${check.times_checked === 1 ? "time" : "times"} by the rules`}</strong>
        {check.history.length > 0 && (
          <span className="muted">
            {" "}
            ({check.history.map((h) => `${formatDate(h.at)}: ${POSITION[h.status].label}`).join(" · ")})
          </span>
        )}
      </p>
      {!checked ? (
        <p className="muted small">{check.found_by ? `Found by ${check.found_by}; not checked again.` : "Not checked by the rules yet."}</p>
      ) : (
        <>
          {check.reason && <p>{check.reason}</p>}
          {(check.documents ?? []).length > 0 && (
            <>
              <h4>Where the document is</h4>
              <ul className="tally-ref-list">
                {(check.documents ?? []).map((d) => (
                  <Place key={`${d.book_id}-${d.page}`} caseId={caseId} p={d} />
                ))}
              </ul>
            </>
          )}
          {(check.mentions ?? []).length > 0 && (
            <>
              <h4>Only mentioned at</h4>
              <ul className="tally-ref-list">
                {(check.mentions ?? []).map((d) => (
                  <Place key={`${d.book_id}-${d.page}`} caseId={caseId} p={d} />
                ))}
              </ul>
            </>
          )}
          <h4>Near miss</h4>
          {(check.near_misses ?? []).length === 0 ? (
            <p className="muted small">None.</p>
          ) : (
            <ul className="tally-ref-list">
              {(check.near_misses ?? []).map((d, i) => (
                <Place key={`${d.book_id}-${d.page}-${i}`} caseId={caseId} p={d}>
                  {check.check_id != null && <NearMissDecision caseId={caseId} checkId={check.check_id} index={i} near={d} memoNo={check.memo_no} itemNo={check.item_no} />}
                </Place>
              ))}
            </ul>
          )}
          <p className="muted small">
            {check.method === "full_read"
              ? `Claude read every page of the case (${check.pages_read_in_full ?? "?"} pages, in ${check.parts ?? "?"} parts), then ${check.pages_read ?? 0} pages again for this article`
              : check.method === "gathered"
                ? `ALIP gathered ${check.pages_gathered ?? "?"} pages for this article; Claude read ${check.pages_given ?? "?"} of the ${check.pages_in_case ?? "?"} pages of the case for it and the articles beside it${check.papers_asked_for ? `, asked for ${check.papers_asked_for} more ${check.papers_asked_for === 1 ? "paper" : "papers"}` : ""}, then read ${check.pages_read ?? 0} pages again for this article alone`
                : `Searched ${check.pages_read ?? 0} pages of the case`}
            {(check.scans_opened ?? []).length > 0 ? `; scans opened: ${(check.scans_opened ?? []).join(", ")}` : ""}. Checked {check.checked_at ? formatDate(check.checked_at) : ""} by{" "}
            {check.model}.
          </p>
        </>
      )}
    </section>
  );
}

/** Rule R9: the counts per memo, the percent found, and what is missing and what to do next. */
export function RulesReport({ caseId, report }: { caseId: number; report: SeizureCheckReport }) {
  const { canWrite } = useAuth();
  const t = report.totals;
  return (
    <section className="tally-panel" aria-label="Report of the check by the rules">
      <div className="tally-cards" role="group" aria-label="Positions under the rules">
        {ORDER.map((p) => (
          <div key={p} className={`tally-card tally-card-${POSITION[p].tone}`}>
            <span className="tally-card-head">{POSITION[p].label}</span>
            <span className="tally-card-value">{p === "NOT_FOUND" ? t.not_found + t.mention_only : t[p.toLowerCase() as keyof typeof t]}</span>
            <span className="tally-card-hint">{POSITION[p].hint}</span>
          </div>
        ))}
      </div>
      <p className="small muted">
        {t.found} of {t.items} articles found ({t.percent_found}%). Found here also counts articles the tally had already found. Model: {report.model}, effort {report.effort}.
      </p>

      <DataTable
        rows={report.memos}
        rowKey={(m) => m.seizure_id}
        caption="Memo by memo"
        noun="memos"
        empty="No seizure memo has been read for this case yet."
        columns={[
          { id: "memo", header: "Memo", value: (m) => m.memo_no, rowHeader: true },
          { id: "items", header: "Articles", value: (m) => m.items, align: "right" },
          { id: "found", header: "Found", value: (m) => m.found, align: "right" },
          { id: "mention", header: "Mention only", value: (m) => m.mention_only, align: "right" },
          { id: "not", header: "Not found (with mention only)", value: (m) => m.not_found + m.mention_only, align: "right" },
          { id: "person", header: "Needs a person", value: (m) => m.needs_person, align: "right" },
          { id: "unchecked", header: "Not checked", value: (m) => m.not_checked, align: "right" },
          { id: "pct", header: "% found", value: (m) => m.percent_found, align: "right", cell: (m) => `${m.percent_found}%` },
          { id: "times", header: "Times searched", value: (m) => m.times_checked, align: "right" },
          { id: "last", header: "Last searched", value: (m) => m.last_checked_at, kind: "nowrap", cell: (m) => (m.last_checked_at ? formatDate(m.last_checked_at) : "—") },
          { id: "missing", header: "Missing items", value: (m) => m.missing.join(", ") || null },
          {
            id: "run",
            header: "Check again",
            value: (m) => m.to_check,
            cell: (m) =>
              canWrite && report.can_run && !report.running ? <StartCheck caseId={caseId} seizureId={m.seizure_id} memoNo={m.memo_no} count={m.to_check} small /> : <span className="muted">{m.to_check}</span>,
          },
        ]}
      />

      <ReportList title="Found on a document without a date" empty="None." items={report.found_without_date.map((x) => ({ ...x, note: x.memo_date_not_stated ? "memo date not stated" : "document undated" }))} />
      <ReportList title="Articles with more than one document" empty="None." items={report.multiple_documents.map((x) => ({ ...x, note: `${x.documents.length} documents` }))} />
      <ReportList
        title="Not found, with a near miss on the date"
        empty="None."
        items={report.date_near_misses.map((x) => ({ ...x, note: `${x.near_miss.file_name ?? "file"} p. ${x.near_miss.page}: ${x.near_miss.reason ?? ""}` }))}
      />
      <h3>What to do next</h3>
      <ReportList title="Originals to ask the court for (not found or only mentioned)" empty="Nothing to ask for." items={report.next_steps.request_from_court} />
      <ReportList title="Scans for a person to look at" empty="Nothing waits for a person." items={report.next_steps.scans_to_check.map((x) => ({ ...x, note: x.reason ?? "" }))} />
    </section>
  );
}

function ReportList({ title, items, empty }: { title: string; empty: string; items: { seized_item_id: number; memo_no: string; item_no: string; description: string; note?: string }[] }) {
  return (
    <details className="tally-refs" open={items.length > 0 && items.length <= 12}>
      <summary>
        {title} ({items.length})
      </summary>
      {items.length === 0 ? (
        <Empty>{empty}</Empty>
      ) : (
        <ul className="tally-ref-list">
          {items.map((x) => (
            <li key={x.seized_item_id}>
              <strong>
                Memo {x.memo_no} · item {x.item_no}
              </strong>
              {x.note ? <span className="muted small"> · {x.note}</span> : null}
              <div className="paper-cell small">{x.description}</div>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}
