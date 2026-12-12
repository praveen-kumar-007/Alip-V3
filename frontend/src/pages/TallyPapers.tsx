import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import * as ep from "../api/endpoints";
import type { PaperListing, PaperRow } from "../api/types";
import { useAuth } from "../auth";
import { Icon } from "../components/icons";
import { copyTone } from "../components/StatusBadge";
import { ActionDialog, Badge, Drawer, Empty, ErrorNote, PageLink, QueryView, useWrite, type Tone } from "../components/ui";
import { copyKindLabel, formatDate } from "../lib/format";
import { OpenPage } from "./Reconciliation";

/** Every paper in the files, read the other way round: is it listed in a seizure memo? (user, 7 December 2026: "all
 * should be shown that found in chargesheet but not in memo, everything should be shown"). */
export type PaperState = "inmemo" | "likely" | "nomemo";

export const PAPER_STATES: Record<PaperState, { label: string; hint: string; tone: Tone; icon: "check" | "eye" | "file" }> = {
  inmemo: { label: "In a seizure memo", hint: "A seizure memo lists this paper", tone: "ok", icon: "check" },
  likely: { label: "To confirm", hint: "A memo article looks like it. A person decides", tone: "warn", icon: "eye" },
  nomemo: { label: "Not in any memo", hint: "In the files, but no seizure memo lists it", tone: "violet", icon: "file" },
};
const ORDER: PaperState[] = ["nomemo", "likely", "inmemo"];

export function paperStateOf(p: Pick<PaperRow, "listed_in">): PaperState {
  if (p.listed_in.some((l) => l.result === "MATCHED")) return "inmemo";
  return p.listed_in.length > 0 ? "likely" : "nomemo";
}

function alike(v: number | string | null | undefined): string {
  if (v == null || v === "") return "";
  const n = Number(v);
  return Number.isFinite(n) ? `${Math.round(n * 100)}% alike` : "";
}
function pagesOf(p: Pick<PaperRow, "page_start" | "page_end">): string {
  if (p.page_start == null) return "page not recorded";
  return p.page_end != null && p.page_end !== p.page_start ? `pp. ${p.page_start}–${p.page_end}` : `p. ${p.page_start}`;
}

type Place = "" | "bundle" | "later";
const PAGE = 40;

export function TallyPapers({ caseId, params, setParam }: { caseId: number; params: URLSearchParams; setParam: (c: Record<string, string>) => void }) {
  const data = useQuery({ queryKey: ["papers-vs-seizure", caseId], queryFn: () => ep.papersVsSeizure(caseId) });
  const state = (params.get("pstate") ?? "") as PaperState | "";
  const q = params.get("pq") ?? "";
  const place = (params.get("place") ?? "") as Place;
  const file = params.get("file") ?? "";
  const kind = params.get("pkind") ?? "";
  const [open, setOpen] = useState<{ id: number; queue: number[] } | null>(null);
  const [shown, setShown] = useState(PAGE);
  const set = (c: Record<string, string>) => {
    setParam(c);
    setShown(PAGE);
  };

  return (
    <QueryView query={data} what="the papers in the files">
      {(d) => {
        const docs = d.documents;
        const counts = { inmemo: 0, likely: 0, nomemo: 0 } as Record<PaperState, number>;
        for (const p of docs) counts[paperStateOf(p)] += 1;
        const nomemoBundle = docs.filter((p) => paperStateOf(p) === "nomemo" && !p.handed_over_later).length;
        const files = Array.from(new Map(docs.filter((p) => p.book_id != null).map((p) => [String(p.book_id), p.file_name ?? `file ${p.book_id}`])).entries());
        const kinds = Array.from(new Set(docs.map((p) => p.kind_name))).sort();
        const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const list = docs.filter((p) => {
          if (state && paperStateOf(p) !== state) return false;
          if (place === "bundle" && p.handed_over_later) return false;
          if (place === "later" && !p.handed_over_later) return false;
          if (file && String(p.book_id) !== file) return false;
          if (kind && p.kind_name !== kind) return false;
          if (words.length) {
            const hay = `${p.description} ${p.file_name ?? ""} ${p.kind_name} ${p.part_code ?? ""} ${p.listed_in.map((l) => `memo ${l.memo_no} item ${l.item_no ?? ""} ${l.written}`).join(" ")}`.toLowerCase();
            if (!words.every((w) => hay.includes(w))) return false;
          }
          return true;
        });
        const openPaper = open ? (docs.find((p) => p.id === open.id) ?? null) : null;
        const at = open ? open.queue.indexOf(open.id) : -1;
        const filtersOn = Boolean(state || q || place || file || kind);
        return (
          <>
            <div className="tally-cards" role="group" aria-label="Show papers by position">
              <Card label="All papers" hint={`${docs.filter((p) => !p.handed_over_later).length} in the charge sheet · ${docs.filter((p) => p.handed_over_later).length} handed over later`} value={docs.length} active={state === ""} onClick={() => set({ pstate: "" })} />
              {ORDER.map((s) => (
                <Card
                  key={s}
                  s={s}
                  label={PAPER_STATES[s].label}
                  hint={s === "nomemo" ? `${nomemoBundle} in the charge sheet · ${counts.nomemo - nomemoBundle} handed over later` : PAPER_STATES[s].hint}
                  value={counts[s]}
                  active={state === s}
                  onClick={() => set({ pstate: state === s ? "" : s })}
                />
              ))}
            </div>

            <section className="tally-panel" aria-label="Papers in the files">
              <div className="tally-toolbar">
                <label className="tally-search">
                  <Icon name="search" />
                  <input type="search" placeholder="Search the papers, files or memo" value={q} onChange={(e) => set({ pq: e.target.value })} aria-label="Search the papers" />
                </label>
                <select aria-label="Where the paper is" value={place} onChange={(e) => set({ place: e.target.value })}>
                  <option value="">Charge sheet and later papers</option>
                  <option value="bundle">In the charge sheet</option>
                  <option value="later">Handed over later (M33)</option>
                </select>
                <select aria-label="File" value={file} onChange={(e) => set({ file: e.target.value })} className="tally-select-wide">
                  <option value="">Every file</option>
                  {files.map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
                <select aria-label="Kind of paper" value={kind} onChange={(e) => set({ pkind: e.target.value })}>
                  <option value="">Every kind</option>
                  {kinds.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              </div>
              <div className="tally-resultline">
                <span>
                  Showing <strong>{list.length}</strong> of {docs.length} papers
                  {state && (
                    <>
                      {" "}
                      · <Badge tone={PAPER_STATES[state].tone}>{PAPER_STATES[state].label}</Badge>
                    </>
                  )}
                </span>
                {filtersOn && (
                  <button type="button" className="btn btn-small btn-quiet" onClick={() => set({ pstate: "", pq: "", place: "", file: "", pkind: "" })}>
                    Clear filters
                  </button>
                )}
              </div>
              {list.length === 0 ? (
                <Empty>{docs.length === 0 ? "No paper has been found in the files yet." : "No paper matches these filters."}</Empty>
              ) : (
                <>
                  <ul className="tally-list" aria-label="Papers in the files">
                    {list.slice(0, shown).map((p) => (
                      <PaperLine key={p.id} caseId={caseId} p={p} onOpen={() => setOpen({ id: p.id, queue: list.map((x) => x.id) })} />
                    ))}
                  </ul>
                  {list.length > shown && (
                    <div className="tally-more">
                      <button type="button" className="btn" onClick={() => setShown((n) => n + PAGE * 2)}>
                        Show more ({list.length - shown} left)
                      </button>
                    </div>
                  )}
                </>
              )}
              <p className="muted small tally-foot">{d.note}</p>
            </section>

            {open && openPaper && (
              <Drawer title={openPaper.file_name ? `${openPaper.file_name} · ${pagesOf(openPaper)}` : `Paper ${openPaper.id}`} onClose={() => setOpen(null)}>
                {open.queue.length > 1 && at >= 0 && (
                  <nav className="tally-stepper" aria-label="Move between papers">
                    <button type="button" className="btn btn-small" disabled={at <= 0} onClick={() => setOpen({ ...open, id: open.queue[at - 1]! })}>
                      ← Previous
                    </button>
                    <span className="muted small">
                      {at + 1} of {open.queue.length}
                    </span>
                    <button type="button" className="btn btn-small" disabled={at >= open.queue.length - 1} onClick={() => setOpen({ ...open, id: open.queue[at + 1]! })}>
                      Next →
                    </button>
                  </nav>
                )}
                <PaperDetail key={openPaper.id} caseId={caseId} p={openPaper} />
              </Drawer>
            )}
          </>
        );
      }}
    </QueryView>
  );
}

function Card({ s, label, hint, value, active, onClick }: { s?: PaperState; label: string; hint: string; value: number; active: boolean; onClick: () => void }) {
  return (
    <button type="button" className={`tally-card${s ? ` tally-card-${PAPER_STATES[s].tone}` : ""}`} aria-pressed={active} onClick={onClick}>
      <span className="tally-card-head">
        {s && (
          <span className="tally-dot" aria-hidden="true">
            <Icon name={PAPER_STATES[s].icon} />
          </span>
        )}
        {label}
      </span>
      <span className="tally-card-value">{value}</span>
      <span className="tally-card-hint">{hint}</span>
    </button>
  );
}

function PaperLine({ caseId, p, onOpen }: { caseId: number; p: PaperRow; onOpen: () => void }) {
  const s = paperStateOf(p);
  const first = p.listed_in[0];
  return (
    <li className={`tally-line tally-line-${PAPER_STATES[s].tone}`}>
      <button type="button" className="tally-line-main" onClick={onOpen} aria-label={`Open the paper at ${p.file_name ?? "file"} ${pagesOf(p)}: ${PAPER_STATES[s].label}`}>
        <span className="tally-line-top">
          <Badge tone={PAPER_STATES[s].tone}>{PAPER_STATES[s].label}</Badge>
          <span className="tally-line-id">{p.handed_over_later ? "Handed over later" : "Charge sheet"}</span>
          <span className="tally-kind">{p.kind_name}</span>
          {p.part_code && <span className="tally-kind">{p.part_code}</span>}
          {s === "likely" && first && alike(first.similarity) && <span className="tally-score">{alike(first.similarity)}</span>}
        </span>
        <span className="tally-line-text">{p.description}</span>
      </button>
      <span className="tally-line-meta">
        <span>
          <PageLink caseId={caseId} bookId={p.book_id} page={p.page_start} end={p.page_end} /> <span className="muted">{p.file_name}</span>
        </span>
        {first ? (
          <span>
            {s === "likely" ? "Likely " : ""}Memo {first.memo_no}
            {first.item_no ? `, item ${first.item_no}` : ""}
            {p.listed_in.length > 1 && <span className="muted"> +{p.listed_in.length - 1} more</span>}
          </span>
        ) : (
          <span className="muted">No seizure memo lists it</span>
        )}
      </span>
      <Icon name="expand" />
    </li>
  );
}

function PaperDetail({ caseId, p }: { caseId: number; p: PaperRow }) {
  const s = paperStateOf(p);
  const explain =
    s === "inmemo"
      ? "A seizure memo lists this paper. The memo line is below, with its page."
      : s === "likely"
        ? "A seizure memo article looks like this paper. Open both pages and compare, then confirm or reject. It does not count until a person confirms it."
        : p.handed_over_later
          ? "The police handed this paper over later, but no seizure memo lists it."
          : "This paper is in the charge sheet, but no seizure memo lists it.";
  return (
    <article className="tally-detail" aria-label={`Paper ${p.id}`}>
      <div className={`tally-verdict tally-verdict-${PAPER_STATES[s].tone}`}>
        <span className="tally-dot" aria-hidden="true">
          <Icon name={PAPER_STATES[s].icon} />
        </span>
        <div>
          <div className="tally-verdict-title">{PAPER_STATES[s].label}</div>
          <p>{explain}</p>
        </div>
      </div>
      <section className="tally-compare tally-compare-one" aria-label="The paper">
        <section>
          <h3>The paper</h3>
          <p className="paper-line">{p.description}</p>
          <dl className="tally-facts">
            <div>
              <dt>Where</dt>
              <dd>{p.handed_over_later ? `Handed over later${p.received_on ? `, received ${formatDate(p.received_on)}` : ""}` : "Charge sheet"}</dd>
            </div>
            <div>
              <dt>Kind</dt>
              <dd>{p.kind_name}</dd>
            </div>
            <div>
              <dt>Original or xerox</dt>
              <dd>
                <Badge tone={copyTone(p.copy_kind)}>{copyKindLabel(p.copy_kind)}</Badge>
              </dd>
            </div>
            {p.part_code && (
              <div>
                <dt>Part</dt>
                <dd>{p.part_code}</dd>
              </div>
            )}
          </dl>
          <OpenPage caseId={caseId} bookId={p.book_id} page={p.page_start} end={p.page_end} fileName={p.file_name} label="Open the paper" />
        </section>
      </section>
      <h3 className="tally-subhead">{p.listed_in.length ? "The seizure memo line" : "Seizure memo"}</h3>
      {p.listed_in.length === 0 ? (
        <Empty>No seizure memo lists this paper.</Empty>
      ) : (
        <ul className="tally-ref-list">
          {p.listed_in.map((l) => (
            <Listing key={`${l.tally_id}-${l.seized_item_id}`} caseId={caseId} paperId={p.id} l={l} />
          ))}
        </ul>
      )}
    </article>
  );
}

function Listing({ caseId, paperId, l }: { caseId: number; paperId: number; l: PaperListing }) {
  const { canWrite } = useAuth();
  const [rejecting, setRejecting] = useState(false);
  const confirm = useWrite(() => ep.confirmMatch(l.tally_id, paperId), undefined, "Match confirmed");
  const reject = useWrite((note: string | null) => ep.rejectMatch(l.tally_id, paperId, note), undefined, "Match rejected");
  const matched = l.result === "MATCHED";
  return (
    <li>
      <div className="row row-between">
        <span>
          <strong>
            Memo {l.memo_no}
            {l.item_no ? `, item ${l.item_no}` : ""}
          </strong>{" "}
          · <PageLink caseId={caseId} bookId={l.memo_book_id} page={l.memo_page} fileName={l.memo_file ?? undefined} />
        </span>
        <span className="row row-tight">
          <Badge tone={matched ? "ok" : "warn"}>{matched ? "matched" : "likely"}</Badge>
          {alike(l.similarity) && <span className="tally-score">{alike(l.similarity)}</span>}
        </span>
      </div>
      <p className="paper-cell">{l.written}</p>
      <div className="muted small">
        {l.matched_on ?? ""}
        {l.confirmed_by ? ` · confirmed by ${l.confirmed_by}` : ""}
      </div>
      {canWrite && (
        <div className="row tally-listing-actions">
          {!matched && (
            <button type="button" className="btn btn-small btn-primary" disabled={confirm.isPending} onClick={() => confirm.mutate(undefined)}>
              <Icon name="check" /> Confirm: it is this article
            </button>
          )}
          <button type="button" className="btn btn-small btn-danger" onClick={() => setRejecting(true)}>
            Reject
          </button>
        </div>
      )}
      <ErrorNote error={confirm.error} title="The match was not confirmed." />
      {rejecting && (
        <ActionDialog
          title={`Reject: this paper is not memo ${l.memo_no}${l.item_no ? `, item ${l.item_no}` : ""}`}
          noteLabel="Note"
          confirmLabel="Reject match"
          danger
          onConfirm={(note) => reject.mutateAsync(note)}
          onClose={() => setRejecting(false)}
        >
          <p>You are saying this paper is not that seized article. The pair is remembered and not proposed again. The rejection is recorded in your name.</p>
        </ActionDialog>
      )}
    </li>
  );
}
