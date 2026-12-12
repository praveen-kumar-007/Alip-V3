import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import * as ep from "../api/endpoints";
import type { NearMiss, NearMisses } from "../api/types";
import { useAuth } from "../auth";
import { Icon } from "../components/icons";
import { ActionDialog, Badge, Empty, PageLink, QueryView, useWrite } from "../components/ui";
import { formatDate } from "../lib/format";
import { POSITION } from "./TallyRulesCheck";

/* Every near miss of the check by the rules (user, 8 December 2026): "some data are available in near miss; I will
 * re-verify and accept". Arranged memo by memo, then article by article; every place an article came close is listed
 * together under its memo and item number, with Accept and Not it. */

type Show = "open" | "accepted" | "set_aside" | "all";

export function useNearMisses(caseId: number) {
  return useQuery({ queryKey: ["near-misses", caseId], queryFn: () => ep.nearMisses(caseId) });
}

interface ArticleGroup {
  seized_item_id: number;
  item_no: string;
  description: string;
  first: NearMiss;
  places: NearMiss[];
}
interface MemoGroup {
  seizure_id: number;
  memo_no: string;
  memo_date_as_written: string | null;
  articles: ArticleGroup[];
}

export function groupNearMisses(rows: NearMiss[]): MemoGroup[] {
  const memos: MemoGroup[] = [];
  const byMemo = new Map<number, MemoGroup>();
  const byArticle = new Map<number, ArticleGroup>();
  for (const r of rows) {
    let m = byMemo.get(r.seizure_id);
    if (!m) {
      m = { seizure_id: r.seizure_id, memo_no: r.memo_no, memo_date_as_written: r.memo_date_as_written, articles: [] };
      byMemo.set(r.seizure_id, m);
      memos.push(m);
    }
    let a = byArticle.get(r.seized_item_id);
    if (!a) {
      a = { seized_item_id: r.seized_item_id, item_no: r.item_no, description: r.description, first: r, places: [] };
      byArticle.set(r.seized_item_id, a);
      m.articles.push(a);
    }
    a.places.push(r);
  }
  return memos;
}

function csvCell(v: unknown): string {
  const s = v == null ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function nearMissCsv(rows: NearMiss[]): string {
  const head = ["Memo", "Memo date", "Item", "Written in the memo", "Date in the line", "Position under the rules", "Place no.", "File", "Page", "Where",
    "Date on the paper", "Words on the paper", "Why the rules did not count it", "Decision", "By", "Note"];
  const count = new Map<number, number>();
  const lines = rows.map((r) => {
    const n = (count.get(r.seized_item_id) ?? 0) + 1;
    count.set(r.seized_item_id, n);
    return [r.memo_no, r.memo_date_as_written, r.item_no, r.description, r.item_date_as_written, POSITION[r.check_status]?.label ?? r.check_status, n, r.file_name,
      r.last_page && r.last_page !== r.page ? `${r.page}-${r.last_page}` : r.page, r.place === "supplementary" ? "supplementary file" : "charge sheet",
      r.date_as_written, r.quote, r.reason, r.decision ? (r.decision.result === "accepted" ? "accepted" : "set aside") : "to decide", r.decision?.by, r.decision?.note]
      .map(csvCell).join(",");
  });
  return "﻿" + [head.join(","), ...lines].join("\r\n");
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function NearMissesView({ caseId }: { caseId: number }) {
  const query = useNearMisses(caseId);
  const [show, setShow] = useState<Show>("open");
  const [memo, setMemo] = useState("");
  const [q, setQ] = useState("");
  return (
    <QueryView query={query} what="the near misses">
      {(data: NearMisses) => {
        const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const rows = data.near_misses.filter((r) => {
          if (show === "open" && r.decision) return false;
          if (show === "accepted" && r.decision?.result !== "accepted") return false;
          if (show === "set_aside" && r.decision?.result !== "set_aside") return false;
          if (memo && r.memo_no !== memo) return false;
          if (words.length) {
            const hay = `memo ${r.memo_no} item ${r.item_no} ${r.description} ${r.quote ?? ""} ${r.reason ?? ""} ${r.file_name ?? ""}`.toLowerCase();
            if (!words.every((w) => hay.includes(w))) return false;
          }
          return true;
        });
        const memos = groupNearMisses(rows);
        const allMemos = Array.from(new Set(data.near_misses.map((r) => r.memo_no)));
        const t = data.totals;
        return (
          <section className="tally-panel near-panel" aria-label="Near misses">
            <p className="near-intro">
              <strong>{t.near_misses} near misses</strong> on {t.articles} articles: the papers that came closest to an article, with the reason the rules did not count them.{" "}
              <strong>{t.to_decide}</strong> on {t.articles_to_decide} articles wait for you · {t.accepted} accepted · {t.set_aside} set aside. Open the page, compare, then
              accept or set aside. Accepting makes the article found, in your name.
            </p>
            <div className="tally-toolbar">
              <div className="segmented" role="group" aria-label="Which near misses">
                {(
                  [
                    ["open", `To decide (${t.to_decide})`],
                    ["accepted", `Accepted (${t.accepted})`],
                    ["set_aside", `Set aside (${t.set_aside})`],
                    ["all", `All (${t.near_misses})`],
                  ] as [Show, string][]
                ).map(([k, label]) => (
                  <button key={k} type="button" aria-pressed={show === k} onClick={() => setShow(k)}>
                    {label}
                  </button>
                ))}
              </div>
              <select aria-label="Seizure memo of the near misses" value={memo} onChange={(e) => setMemo(e.target.value)}>
                <option value="">Every memo</option>
                {allMemos.map((m) => (
                  <option key={m} value={m}>
                    Memo {m}
                  </option>
                ))}
              </select>
              <label className="tally-search">
                <Icon name="search" />
                <input type="search" placeholder="Search memo, item or words" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search the near misses" />
              </label>
              <span className="tally-spacer" />
              <button type="button" className="btn" onClick={() => download(`near-misses-case-${caseId}.csv`, nearMissCsv(rows))}>
                <Icon name="download" /> Download list (Excel)
              </button>
            </div>
            {memos.length === 0 ? (
              <Empty>{data.near_misses.length === 0 ? "No near miss yet: run the check by the rules first." : "No near miss matches these filters."}</Empty>
            ) : (
              memos.map((m) => (
                <details key={m.seizure_id} className="near-memo" open={memos.length <= 6 || Boolean(memo)}>
                  <summary>
                    <strong>Memo {m.memo_no}</strong>
                    {m.memo_date_as_written ? <span className="muted"> · dated {m.memo_date_as_written}</span> : null}
                    <span className="muted">
                      {" "}
                      · {m.articles.length} {m.articles.length === 1 ? "article" : "articles"} · {m.articles.reduce((n, a) => n + a.places.length, 0)} near misses
                    </span>
                  </summary>
                  <ol className="near-articles">
                    {m.articles.map((a) => (
                      <NearArticle key={a.seized_item_id} caseId={caseId} memoNo={m.memo_no} group={a} />
                    ))}
                  </ol>
                </details>
              ))
            )}
          </section>
        );
      }}
    </QueryView>
  );
}

function NearArticle({ caseId, memoNo, group }: { caseId: number; memoNo: string; group: ArticleGroup }) {
  const f = group.first;
  const pos = POSITION[f.check_status];
  const found = f.tally_status === "MATCHED" || f.tally_status === "PARTIAL";
  return (
    <li className="near-article" aria-label={`Memo ${memoNo}, item ${group.item_no}: near misses`}>
      <div className="near-article-head">
        <strong>
          Memo {memoNo} · item {group.item_no}
        </strong>
        <Badge tone={found ? "ok" : pos.tone}>{found ? "Found" : pos.label}</Badge>
        <span className="muted small">
          {group.places.length} {group.places.length === 1 ? "place" : "places"} came close
        </span>
        <span className="small">
          Listed at <PageLink caseId={caseId} bookId={f.listed_book_id} page={f.listed_page} />
        </span>
      </div>
      <p className="paper-line">{group.description}</p>
      {(f.item_date_as_written || f.amount_as_written) && (
        <p className="small muted">
          In the memo line: {f.item_date_as_written ? `date ${f.item_date_as_written}` : "no date"}
          {f.amount_as_written ? ` · amount ${f.amount_as_written}` : ""}
        </p>
      )}
      <ol className="near-places">
        {group.places.map((p, i) => (
          <NearPlace key={`${p.check_id}-${p.idx}`} caseId={caseId} memoNo={memoNo} p={p} n={i + 1} of={group.places.length} />
        ))}
      </ol>
    </li>
  );
}

function NearPlace({ caseId, memoNo, p, n, of }: { caseId: number; memoNo: string; p: NearMiss; n: number; of: number }) {
  const { canWrite } = useAuth();
  const [asking, setAsking] = useState<"accept" | "aside" | null>(null);
  const decide = useWrite((a: { accept: boolean; note: string | null }) => ep.decideNearMiss(caseId, { check_id: p.check_id, index: p.idx, accept: a.accept, note: a.note }));
  const label = useMemo(() => `Memo ${memoNo}, item ${p.item_no}, place ${n} of ${of}`, [memoNo, p.item_no, n, of]);
  return (
    <li className={`near-place${p.decision ? ` near-place-${p.decision.result}` : ""}`} aria-label={label}>
      <div className="row row-between">
        <span>
          <strong>
            Place {n} of {of}
          </strong>{" "}
          · {p.place === "supplementary" ? "Supplementary file" : "Charge sheet"} ·{" "}
          <PageLink caseId={caseId} bookId={p.book_id} page={p.page} end={p.last_page && p.last_page > p.page ? p.last_page : undefined} />
          {p.date_as_written ? <span className="muted small"> · dated {p.date_as_written}</span> : <span className="muted small"> · no date on it</span>}
        </span>
        {p.decision ? (
          <Badge tone={p.decision.result === "accepted" ? "ok" : "neutral"}>
            {p.decision.result === "accepted" ? "Accepted" : "Set aside"} by {p.decision.by}
            {p.decision.at ? `, ${formatDate(p.decision.at)}` : ""}
          </Badge>
        ) : (
          canWrite && (
            <span className="row row-tight">
              <button type="button" className="btn btn-small btn-primary" onClick={() => setAsking("accept")}>
                <Icon name="check" /> Accept: it is this article
              </button>
              <button type="button" className="btn btn-small" onClick={() => setAsking("aside")}>
                Not it
              </button>
            </span>
          )
        )}
      </div>
      {p.file_name && <div className="muted small">{p.file_name}</div>}
      {p.quote && <div className="paper-cell small">“{p.quote}”</div>}
      {p.reason && <div className="small">Why the rules did not count it: {p.reason}</div>}
      {p.decision?.note && <div className="small muted">Note: {p.decision.note}</div>}
      {asking && (
        <ActionDialog
          title={asking === "accept" ? `Accept: memo ${memoNo}, item ${p.item_no} is on file p. ${p.page}` : `Not it: memo ${memoNo}, item ${p.item_no}, file p. ${p.page}`}
          noteLabel={asking === "accept" ? "What you checked (optional)" : "Why it is not this article (optional)"}
          confirmLabel={asking === "accept" ? "Accept as found" : "Set aside"}
          onConfirm={(note) => decide.mutateAsync({ accept: asking === "accept", note })}
          onClose={() => setAsking(null)}
        >
          {asking === "accept" ? (
            <p>
              You have looked at the page and it <strong>is</strong> this article. The article becomes <strong>Found</strong>, with this page as its paper, recorded in your
              name. The reason the rules gave stays on record.
            </p>
          ) : (
            <p>This paper is not the article. It stays on record as set aside, in your name.</p>
          )}
          {p.quote && <p className="paper-line">{p.quote}</p>}
        </ActionDialog>
      )}
    </li>
  );
}
