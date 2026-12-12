import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { UploadedBook } from "../api/types";
import { useAuth } from "../auth";
import { ChargeSheetsForm, emptyRow, sheetProblems, toSaid, type SheetRow } from "../components/ChargeSheetsForm";
import { EmptyState, PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { ErrorNote, Field } from "../components/ui";
import { shortHash } from "../lib/format";

type Kind = "chargesheet" | "supplementary";

/** Why a supplementary upload may not start. Empty = it may. The server checks the same things again. */
export function supplementaryProblems(reportId: string, receivedOn: string, files: File | File[] | null): string[] {
  const problems: string[] = [];
  if (!reportId) problems.push("Choose the report these documents are for.");
  if (!receivedOn) problems.push("Give the date the documents were received.");
  if (!files || (Array.isArray(files) && files.length === 0)) problems.push("Choose the PDF file.");
  return problems;
}

type Sent = { name: string; book?: UploadedBook; error?: unknown };

export function UploadPage() {
  const { caseId, caseData } = useCase();
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<Kind | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [reportId, setReportId] = useState("");
  const [receivedOn, setReceivedOn] = useState("");
  const [progress, setProgress] = useState<{ index: number; fraction: number } | null>(null);
  const [tried, setTried] = useState(false);
  const [sent, setSent] = useState<{ kind: Kind; results: Sent[] } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  // which charge sheets the file holds (D-48): said by the person when the case has, or will have, more than one
  const firKnown = [...new Set(caseData.reports.map((r) => r.fir_no).filter((f): f is string => Boolean(f) && f !== "[not stated]"))];
  const hasMain = caseData.reports.some((r) => r.report_type === "original");
  const [wantSay, setSay] = useState(false); // automatic unless the person asks to say it (D-49)
  const say = wantSay && files.length <= 1; // pages are said for one file; several files are always worked out together
  const [sheets, setSheets] = useState<SheetRow[]>([emptyRow(hasMain ? "supplementary" : "original", firKnown.length === 1 ? firKnown[0] : "")]);

  if (!canWrite) {
    return (
      <EmptyState icon="upload" title="Uploading needs the reviewer role">
        <p>Your sign-in can read the case but not add files to it.</p>
      </EmptyState>
    );
  }

  const problems = kind === "supplementary" ? supplementaryProblems(reportId, receivedOn, files) : [...(files.length > 0 ? [] : ["Choose the PDF file."]), ...(say ? sheetProblems(sheets, null) : [])];
  const busy = progress !== null;

  /** One file after the other (each becomes its own file of the case, with its own job); a file the server refuses does
   * not stop the others, and each result is shown by its name. */
  async function start() {
    setTried(true);
    if (!kind || files.length === 0 || problems.length > 0) return; // refuses to start without what is required
    const chosen = files;
    const results: Sent[] = [];
    setSent(null);
    for (const [index, f] of chosen.entries()) {
      setProgress({ index, fraction: 0 });
      const onProgress = (fraction: number) => setProgress({ index, fraction });
      try {
        const book =
          kind === "chargesheet" ? await ep.uploadChargeSheet(caseId, f, onProgress, say ? toSaid(sheets) : undefined) : await ep.uploadSupplementary(caseId, f, Number(reportId), receivedOn, onProgress);
        results.push({ name: f.name, book });
      } catch (err: unknown) {
        results.push({ name: f.name, error: err });
      }
      setSent({ kind, results: [...results] });
    }
    setProgress(null);
    setFiles(chosen.filter((_, i) => results[i]?.error));
    setTried(false);
    if (results.every((r) => !r.error)) {
      if (fileRef.current) fileRef.current.value = "";
      setSheets((s) => [emptyRow("supplementary", s[0]?.fir_no ?? "")]); // the next file: not the same charge sheet by mistake
    }
    await queryClient.invalidateQueries();
  }

  return (
    <div>
      <PageHeader title="Upload" sub="Only PDF files. The file is stored untouched with its SHA-256 fingerprint; every upload becomes a new file of the case." />
      <p className="inline-label">What are you uploading?</p>
      <div className="row upload-buttons">
        <button type="button" className={`btn btn-large${kind === "chargesheet" ? " btn-primary" : ""}`} aria-pressed={kind === "chargesheet"} disabled={busy} onClick={() => setKind("chargesheet")}>
          Upload charge sheet
        </button>
        <button type="button" className={`btn btn-large${kind === "supplementary" ? " btn-primary" : ""}`} aria-pressed={kind === "supplementary"} disabled={busy} onClick={() => setKind("supplementary")}>
          Upload additional documents handed over by the police (M33)
        </button>
      </div>

      {kind && (
        <form
          className="card stack"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void start();
          }}
        >
          <h2>{kind === "chargesheet" ? "Charge sheet" : "Additional documents handed over by the police (M33)"}</h2>
          {kind === "supplementary" && (
            <>
              <p className="muted">
                These are the papers the police handed over later: documents named in the seizure memos that were not in the charge sheet as first given. One handover may be
                several PDFs: choose them all at once and they are uploaded one after the other, each as its own file with the same report and date. A CD or pen drive is recorded
                as a physical object; nothing inside it is opened. The report they are for and the date received are both required. After the upload the
                Tally is worked out again by itself.
              </p>
              {caseData.reports.length === 0 && (
                <p className="error-inline" role="alert">
                  This case has no report yet, so there is nothing to attach additional documents to. Upload the charge sheet first.
                </p>
              )}
              <Field label="For which report (required)">
                {(id) => (
                  <select id={id} aria-required="true" value={reportId} onChange={(e) => setReportId(e.target.value)}>
                    <option value="">choose a report</option>
                    {caseData.reports.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label="Date received (required)">{(id) => <input id={id} type="date" aria-required="true" value={receivedOn} onChange={(e) => setReceivedOn(e.target.value)} />}</Field>
            </>
          )}
          <Field label={kind === "chargesheet" ? "PDF files" : "PDF file"} hint={kind === "supplementary" ? "You may choose several PDFs at once." : "Choose all the charge sheet PDFs of the case at once: the main one and every supplementary one, in any order."}>
            {(id) => (
              <input
                id={id}
                ref={fileRef}
                type="file"
                accept="application/pdf,.pdf"
                multiple
                disabled={busy}
                onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
              />
            )}
          </Field>
          {kind === "chargesheet" && (
            <fieldset className="fieldset-plain stack">
              <legend>Main and supplementary charge sheets</legend>
              <label className="check">
                <input type="radio" name="say-sheets" checked={!say} disabled={busy} onChange={() => setSay(false)} /> Automatic (recommended)
              </label>
              {!say && (
                <p className="muted small">
                  When all the files are read, ALIP and Claude look at them together and work out which charge sheets they hold, which pages belong to each, and which is the main one
                  (the earliest) and which are supplementary. Then the accused, witnesses and the rest are read, each under its own charge sheet. You need not do anything. You can
                  correct it later under Overview, Reports, “Charge sheets in a file”, without reading anything again.
                </p>
              )}
              <label className="check">
                <input type="radio" name="say-sheets" checked={say} disabled={busy || files.length > 1} onChange={() => setSay(true)} /> I will say it myself (one file at a time)
              </label>
              {say && <ChargeSheetsForm rows={sheets} onChange={setSheets} known={caseData.reports.map((r) => r.label)} disabled={busy} />}
            </fieldset>
          )}
          {files.length > 1 && (
            <ol className="plain-list tight">
              {files.map((f, i) => (
                <li key={`${i}-${f.name}`}>
                  {f.name} <span className="muted small">({(f.size / 1048576).toFixed(1)} MB)</span>
                </li>
              ))}
            </ol>
          )}
          {tried && problems.length > 0 && (
            <ul className="error-inline" role="alert">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
          {progress && (
            <div>
              <label htmlFor="upload-progress">
                Uploading{files.length > 1 ? ` file ${progress.index + 1} of ${files.length} (${files[progress.index]?.name ?? ""})` : ""}: {Math.round(progress.fraction * 100)}%
              </label>
              <progress id="upload-progress" max={1} value={progress.fraction} />
            </div>
          )}
          <div className="row">
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Uploading…" : files.length > 1 ? `Start upload of ${files.length} files` : "Start upload"}
            </button>
          </div>
        </form>
      )}

      {sent &&
        sent.results.map((r, i) =>
          r.error ? (
            <ErrorNote key={`${i}-${r.name}`} error={r.error} title={`${r.name} was not uploaded.`} />
          ) : (
            <div key={`${i}-${r.name}`} className="notice" role="status">
              <p>
                <strong>{r.name}</strong> was stored as a new {sent.kind === "chargesheet" ? "charge sheet" : "supplementary"} file
                {typeof r.book?.page_count === "number" ? ` of ${r.book.page_count} pages` : ""}
                {typeof r.book?.sha256 === "string" ? ` (SHA-256 ${shortHash(r.book.sha256)})` : ""}.{" "}
                {typeof r.book?.job_id === "number" ? (
                  <Link to={`/cases/${caseId}?tab=jobs#job-${r.book.job_id}`}>Processing is queued as job {r.book.job_id}: see its progress</Link>
                ) : (
                  <Link to={`/cases/${caseId}?tab=jobs`}>See the jobs of this case</Link>
                )}
              </p>
            </div>
          ),
        )}
    </div>
  );
}
