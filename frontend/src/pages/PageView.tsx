import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { PageRow, Reading } from "../api/types";
import { useAuth } from "../auth";
import { ChooseReading } from "../components/ChooseReading";
import { DiffView } from "../components/DiffView";
import { PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { PageViewer } from "../components/PageViewer";
import { Badge, Empty, ErrorNote, Field, PageLink, QueryView, Quote, Section, useWrite } from "../components/ui";
import { humanise, pagePath, text, who } from "../lib/format";

export function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable);
}

export function PageViewPage() {
  const { caseId, caseData } = useCase();
  const params = useParams();
  const navigate = useNavigate();
  const bookId = Number(params.bookId);
  const filePage = Number(params.filePage);
  const book = caseData.books.find((b) => b.id === bookId);
  const pages = useQuery({ queryKey: ["book-pages", bookId], queryFn: () => ep.bookPages(bookId), enabled: Boolean(book) });
  const count = book?.page_count ?? 0;

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (isTyping(e.target) || e.altKey || e.ctrlKey || e.metaKey) return;
      if (document.querySelector('[role="dialog"]')) return;
      if (e.key === "ArrowLeft" && filePage > 1) navigate(pagePath(caseId, bookId, filePage - 1));
      if (e.key === "ArrowRight" && filePage < count) navigate(pagePath(caseId, bookId, filePage + 1));
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [caseId, bookId, filePage, count, navigate]);

  if (!book) return <Empty>This case has no file with that number.</Empty>;

  return (
    <div>
      <PageHeader
        title="Page viewer"
        sub="The page as scanned, beside what the two readings made of it. The file page is the page's position in the PDF; every reference uses it."
        actions={
          <>
            <Field label="File">
              {(id) => (
                <select id={id} value={bookId} onChange={(e) => navigate(pagePath(caseId, Number(e.target.value), 1))}>
                  {caseData.books.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.file_name} ({b.page_count} pages)
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Link className="btn" to={`/cases/${caseId}/books/${bookId}/spans`}>
              Spans of this file
            </Link>
          </>
        }
      />
      <QueryView query={pages} what="the pages of the file" isEmpty={(d) => d.length === 0} empty="This file has no page rows.">
        {(list) => {
          const page = list.find((p) => p.file_page === filePage);
          return (
            <div className="viewer-layout">
              <PageList caseId={caseId} bookId={bookId} pages={list} current={filePage} />
              {page ? (
                <OnePage key={page.id} caseId={caseId} bookId={bookId} fileName={book.file_name} page={page} count={count} />
              ) : (
                <Empty>
                  This file has no file page {params.filePage}. It has pages 1 to {count}.
                </Empty>
              )}
            </div>
          );
        }}
      </QueryView>
    </div>
  );
}

function PageList({ caseId, bookId, pages, current }: { caseId: number; bookId: number; pages: PageRow[]; current: number }) {
  return (
    <nav className="page-list" aria-label="Pages of this file">
      <ol>
        {pages.map((p) => (
          <li key={p.id}>
            <Link to={pagePath(caseId, bookId, p.file_page)} aria-current={p.file_page === current ? "page" : undefined} className={p.file_page === current ? "active" : ""}>
              <span className="page-list-no">file p. {p.file_page}</span>
              <span className="page-list-printed">{p.printed_page != null ? `printed ${p.printed_page}` : "printed: not read"}</span>
              <span className="chips">
                {(p.spans ?? []).map((s) => (
                  <span
                    key={s.span_id}
                    className={`chip${s.code === "X99" ? " chip-bad" : s.review_state === "needs_person" ? " chip-warn" : s.confirmed || s.review_state === "auto" ? " chip-ok" : ""}`}
                    title={
                      s.confirmed
                        ? "confirmed by a person"
                        : s.review_state === "needs_person"
                          ? `needs a person: ${(s.review_reasons ?? []).join(" · ")}`
                          : s.review_state === "auto"
                            ? "accepted automatically: no check found anything against this label"
                            : "not confirmed"
                    }
                  >
                    {s.code}
                    {s.confirmed ? " ✓" : s.review_state === "needs_person" ? " ?" : ""}
                  </span>
                ))}
                {(p.spans ?? []).length === 0 && <span className="chip chip-bad">no span</span>}
                {p.open_disagreements > 0 && <span className="chip chip-warn">{p.open_disagreements} reading{p.open_disagreements === 1 ? "" : "s"} differ</span>}
                {p.open_issues > 0 && <span className="chip chip-warn">{p.open_issues} open issue{p.open_issues === 1 ? "" : "s"}</span>}
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function OnePage({ caseId, bookId, fileName, page, count }: { caseId: number; bookId: number; fileName: string; page: PageRow; count: number }) {
  const { canWrite } = useAuth();
  const navigate = useNavigate();
  const ocr = useQuery({ queryKey: ["page-ocr", page.id], queryFn: () => ep.pageOcr(page.id) });
  const spans = useQuery({ queryKey: ["book-spans", bookId], queryFn: () => ep.bookSpans(bookId) });
  const [hover, setHover] = useState<number | null>(null);
  const [jump, setJump] = useState("");
  const boxes = (ocr.data?.disagreements ?? []).map((d) => ({ id: d.id, wordBox: d.word_box, digit: d.is_digit, label: `${d.reading_1} / ${d.reading_2}` }));
  const covering = (spans.data ?? []).filter((s) => s.start_page <= page.file_page && page.file_page <= s.end_page);

  function go(e: FormEvent) {
    e.preventDefault();
    const n = Number(jump);
    if (Number.isInteger(n) && n >= 1 && n <= count) {
      navigate(pagePath(caseId, bookId, n));
      setJump("");
    }
  }

  return (
    <div className="viewer-main">
      <div className="viewer-bar">
        <div className="row">
          <Link className={`btn btn-small${page.file_page <= 1 ? " btn-disabled" : ""}`} aria-disabled={page.file_page <= 1} to={pagePath(caseId, bookId, Math.max(1, page.file_page - 1))}>
            ← Previous
          </Link>
          <Link className={`btn btn-small${page.file_page >= count ? " btn-disabled" : ""}`} aria-disabled={page.file_page >= count} to={pagePath(caseId, bookId, Math.min(count, page.file_page + 1))}>
            Next →
          </Link>
          <form className="row" onSubmit={go}>
            <label htmlFor="jump-page" className="inline-label">
              Go to FILE page
            </label>
            <input id="jump-page" className="input-num" type="number" min={1} max={count} value={jump} onChange={(e) => setJump(e.target.value)} />
            <button type="submit" className="btn btn-small" disabled={!jump}>
              Go
            </button>
          </form>
          <span className="muted small">Left and right arrow keys also turn the page.</span>
        </div>
        <dl className="page-numbers">
          <div className="page-number-file">
            <dt>FILE page</dt>
            <dd>
              {page.file_page} of {count} <span className="muted">({fileName})</span>
            </dd>
          </div>
          <div className="page-number-printed">
            <dt>PRINTED page</dt>
            <dd>
              {page.printed_page != null ? page.printed_page : "not read"}{" "}
              <span className="muted small">
                {page.printed_page_source ? `source: ${humanise(page.printed_page_source)}` : "source not stated"}
                {page.printed_page_confidence != null ? ` · confidence ${page.printed_page_confidence}` : ""}
              </span>
            </dd>
          </div>
          <div>
            <dt>Offset (printed minus file)</dt>
            <dd>{text(page.page_offset)}</dd>
          </div>
          <div>
            <dt>Typed part</dt>
            <dd>
              {page.typed_part_no != null ? `part ${page.typed_part_no}` : "not stated"}
              {page.part_page != null ? `, page ${page.part_page} of the part` : ""}
            </dd>
          </div>
          <div>
            <dt>Page</dt>
            <dd>
              {page.is_blank ? <Badge tone="warn">blank</Badge> : "not blank"} · {page.typed_text ? "typed page: exact text from the file, no OCR needed" : page.has_text_layer ? "has a text layer" : "no text layer"} · {page.readings} reading
              {page.readings === 1 ? "" : "s"}
            </dd>
          </div>
        </dl>
        {canWrite && <PrintedNumberForm page={page} />}
        {page.duplicate_of && page.duplicate_of.length > 0 && (
          <p>
            <Badge tone="info">duplicate page</Badge>{" "}
            {page.duplicate_of.map((d, n) => (
              <span key={n}>
                {d.kind} copy of <PageLink caseId={caseId} bookId={d.original_book_id} page={d.original_file_page} /> in file {d.original_book_id}
                {d.similarity != null ? ` (similarity ${d.similarity})` : ""}.{" "}
              </span>
            ))}
            Duplicate pages are linked, never deleted.
          </p>
        )}
      </div>

      <div className="viewer-split">
        <div>{page.has_image ? <PageViewer pageId={page.id} filePage={page.file_page} boxes={boxes} activeBoxId={hover} onHoverBox={setHover} /> : <Empty>No image is stored for this page.</Empty>}</div>
        <div className="viewer-side">
          <Section title="Spans covering this page">
            <QueryView query={spans} what="the spans">
              {() =>
                covering.length === 0 ? (
                  <Empty>No span covers this page.</Empty>
                ) : (
                  <ul className="plain-list">
                    {covering.map((s) => (
                      <li key={s.id}>
                        <span className="code">{s.code}</span> {s.code_name} · file pp. {s.start_page}-{s.end_page} · region {s.region} · report {s.report_label ?? "none"} ·{" "}
                        {s.confirmed_by ? (
                          <Badge tone="ok">confirmed by {s.confirmed_by}</Badge>
                        ) : s.review_state === "needs_person" ? (
                          <Badge tone="warn">needs a person</Badge>
                        ) : s.review_state === "auto" ? (
                          <Badge tone="ok">accepted automatically</Badge>
                        ) : (
                          <Badge tone="pending">not confirmed</Badge>
                        )}{" "}
                        <Link to={`/cases/${caseId}/books/${bookId}/spans?span=${s.id}`}>open in Spans</Link>
                        {!s.confirmed_by &&
                          s.review_state === "needs_person" &&
                          (s.review_reasons ?? []).map((r) => (
                            <div key={r} className="small">
                              why: {r}
                            </div>
                          ))}
                        {s.evidence_text && (
                          <div className="small">
                            suggested by {who(s.suggested_by, "not stated")}: <Quote>{s.evidence_text}</Quote>
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                )
              }
            </QueryView>
          </Section>

          <Section title="Where the readings disagree">
            <QueryView query={ocr} what="the readings" isEmpty={(d) => d.disagreements.length === 0} empty="The readings of this page do not disagree anywhere.">
              {(d) => (
                <div className="stack">
                  {d.disagreements.map((dis) => (
                    <div key={dis.id} className={hover === dis.id ? "hovered" : ""}>
                      <ChooseReading d={dis} canWrite={canWrite} onHover={setHover} />
                    </div>
                  ))}
                </div>
              )}
            </QueryView>
          </Section>
        </div>
      </div>

      <Section title="Readings of this page, side by side">
        <QueryView query={ocr} what="the readings" isEmpty={(d) => d.readings.length === 0} empty="No reading of this page is stored.">
          {(d) => <Readings readings={d.readings} />}
        </QueryView>
      </Section>
    </div>
  );
}

function ReadingMeta({ r }: { r: Reading }) {
  return (
    <p className="muted small">
      version: {text(r.engine_version)} · average confidence: {r.avg_confidence != null ? `${r.avg_confidence}%` : "not stated"} · words: {text(r.word_count)} · low-confidence words:{" "}
      {text(r.low_conf_words)}
    </p>
  );
}

function Readings({ readings }: { readings: Reading[] }) {
  const [a, b] = readings;
  if (readings.length === 2 && a && b) {
    return <DiffView leftLabel={`Reading: ${a.engine}`} rightLabel={`Reading: ${b.engine}`} left={a.text} right={b.text} leftMeta={<ReadingMeta r={a} />} rightMeta={<ReadingMeta r={b} />} />;
  }
  return (
    <div className="diff">
      {readings.map((r) => (
        <div className="diff-col" key={r.engine}>
          <h4>Reading: {r.engine}</h4>
          <ReadingMeta r={r} />
          {r.text ? <pre className="paper-text">{r.text}</pre> : <p className="muted">no text returned</p>}
        </div>
      ))}
      {readings.length === 1 && <p className="hint diff-note">Only one reading is stored, so there is nothing to compare it with.</p>}
    </div>
  );
}

function PrintedNumberForm({ page }: { page: PageRow }) {
  const [value, setValue] = useState(page.printed_page != null ? String(page.printed_page) : "");
  const save = useWrite((n: number | null) => ep.setPrintedNumber(page.id, n));
  const trimmed = value.trim();
  const valid = trimmed === "" || (/^\d{1,5}$/.test(trimmed) && Number(trimmed) <= 99999);
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) save.mutate(trimmed === "" ? null : Number(trimmed));
      }}
    >
      <label htmlFor="printed-number" className="inline-label">
        Correct the PRINTED page number (leave empty if none is printed)
      </label>
      <input id="printed-number" className="input-num" inputMode="numeric" value={value} aria-invalid={!valid} onChange={(e) => setValue(e.target.value)} />
      <button type="submit" className="btn btn-small" disabled={!valid || save.isPending}>
        Save printed number
      </button>
      {save.isSuccess && <span role="status">Saved.</span>}
      <ErrorNote error={save.error} />
    </form>
  );
}
