import { useQuery } from "@tanstack/react-query";
import * as ep from "../api/endpoints";
import type { SegmentCode } from "../api/types";
import { DataTable } from "../components/DataTable";
import { PageHeader } from "../components/kit";
import { Badge, QueryView, Section } from "../components/ui";

/** The Help screen: what ALIP v3 does, the order of work, what every screen and every word means.
 *  Plain English for the advocate and the office. The list of codes is read from the system itself,
 *  so it always matches what the screens use. */
export function HelpPage() {
  const codes = useQuery({ queryKey: ["segment-codes"], queryFn: ep.segmentCodes });
  return (
    <div className="help">
      <PageHeader
        title="Help: how to use ALIP v3"
        sub="ALIP v3 breaks a charge sheet into labelled pieces, ties every piece to its page, reads the seizure list, and compares what the police wrote with what they actually supplied. A machine proposes; a person confirms. Nothing is final until you confirm it."
      />
      <nav aria-label="On this page" className="notice">
        <strong>On this page: </strong>
        <a href="#quick">Quick start</a> · <a href="#steps">The work, step by step</a> · <a href="#screens">The screens</a> ·{" "}
        <a href="#words">Words used</a> · <a href="#statuses">The nine statuses</a> · <a href="#tally">The tally</a> ·{" "}
        <a href="#machine">What the machine does</a> · <a href="#codes">All the codes</a> · <a href="#trouble">When something looks wrong</a>
      </nav>

      <Section title="Quick start" id="quick">
        <ol className="stack">
          <li>
            <strong>Create a case.</strong> Overview or Cases (in the side bar) → New case. Give it a label your office uses (for example “ALIP 1004 Valsad”).
          </li>
          <li>
            <strong>Upload the charge sheet PDF.</strong> Open the case → the Upload tab → “Upload charge sheet”. One PDF may hold one report or several;
            you may also upload several PDFs.
          </li>
          <li>
            <strong>Wait for the reading.</strong> The Jobs tab of the case Overview shows the job; click it to see each stage. A large scan can take a
            long time; you can close the page and come back. When the reading ends, a second job fills the Parts by itself from the suggested spans;
            a label nothing speaks against is accepted automatically, and only a conflict or a mismatch is put to you.
          </li>
          <li>
            <strong>Review.</strong> Confirm where each report starts and ends (case Overview → Reports and boundaries), confirm or correct the spans
            (Spans), settle the issues (Issues), and decide the statuses (Status board).
          </li>
          <li>
            <strong>Press “Continue processing”</strong> (case Overview → Files → the file). The system reads the details again, reads the seizure list and runs the tally. The seizure
            list and the tally work only on what you confirmed.
          </li>
          <li>
            <strong>Later papers from the police:</strong> Upload → “Upload additional documents handed over by the police (M33)”, choose the report they are for and the date you
            received them. The tally runs again by itself for the items still open.
          </li>
          <li>
            <strong>Use the result.</strong> Tally shows what was written, what was supplied and what is missing; Export gives the list for the
            application for copies.
          </li>
        </ol>
      </Section>

      <Section title="The work, step by step" id="steps">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Step</th>
                <th scope="col">What the system does</th>
                <th scope="col">What you do</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">1. Store</th>
                <td>Saves the PDF untouched and records its fingerprint (SHA-256). The same file cannot be uploaded twice in one case.</td>
                <td>Nothing. “Verify file” (case Overview → Files) re-checks the fingerprint at any time.</td>
              </tr>
              <tr>
                <th scope="row">2. Read twice</th>
                <td>Two different reading engines read every page. Where they disagree on a number, an issue is raised.</td>
                <td>On Issues, look at the page and choose the correct reading. The machine readings are never overwritten.</td>
              </tr>
              <tr>
                <th scope="row">3. Page numbers</th>
                <td>Reads the number printed on each page and compares it with the page’s position in the file.</td>
                <td>Check issues that say printed pages are missing or repeat: a page may really be missing from the copy.</td>
              </tr>
              <tr>
                <th scope="row">4. Index and reports</th>
                <td>Reads the bundle’s index as written and suggests where each report (main, supplementary) starts and ends.</td>
                <td>Confirm, correct or reject each report (case Overview → Reports and boundaries). Add one by hand if the system missed it.</td>
              </tr>
              <tr>
                <th scope="row">5. Repeated pages</th>
                <td>Links pages that repeat. It never deletes a page.</td>
                <td>Nothing, unless an issue asks whether two near-identical pages really differ.</td>
              </tr>
              <tr>
                <th scope="row">6. Label the pages</th>
                <td>Suggests a code for each stretch of pages (a “span”), with the words that made it think so.</td>
                <td>On Spans: confirm, correct or reject. A page left as X99 is “not yet labelled” and must be given a real code.</td>
              </tr>
              <tr>
                <th scope="row">7. Statuses</th>
                <td>For each report and each of the 34 required pieces, suggests a status where the pages decide it.</td>
                <td>On the Status board, decide every cell marked “to decide”. The system never guesses “missing”.</td>
              </tr>
              <tr>
                <th scope="row">8. Details (the 23 parts)</th>
                <td>From the spans you confirmed, extracts accused, witnesses, sections, statements and so on, each with its page and the exact words.</td>
                <td>On Parts: confirm what is right; correct what is wrong (the old value is kept, not erased); add what was missed.</td>
              </tr>
              <tr>
                <th scope="row">8a. Merged charge sheets</th>
                <td>
                  Puts the main charge sheet and every supplementary charge sheet of the FIR into one table: each accused, witness, section, document and seizure once, with
                  how many charge sheets name it and the file and page in each. With one charge sheet, the same table is filled from it.
                </td>
                <td>Upload each supplementary charge sheet with “Upload charge sheet”, not as additional documents. Decide uncertain names on People and places.</td>
              </tr>
              <tr>
                <th scope="row">9. Seizure list</th>
                <td>Reads each seizure memo’s items exactly as written, and the numbers on them (cheque, contract note, account, serial).</td>
                <td>On Seizure list: check the items against the page. Issues tell you if a line could not be read as an item.</td>
              </tr>
              <tr>
                <th scope="row">10. Tally</th>
                <td>Matches each seized item with the papers supplied: first inside the charge sheet bundle, then in later uploads.</td>
                <td>On Tally: confirm or reject “probable” matches. On Conflicts: decide where one number sits on two articles.</td>
              </tr>
              <tr>
                <th scope="row">11. Finish</th>
                <td>Refuses to mark a book finished while any page is unlabelled or unconfirmed, a status is undecided, or a serious issue is open.</td>
                <td>“Mark finished” (case Overview → Files). If it refuses, it tells you exactly what is left.</td>
              </tr>
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="The screens" id="screens">
        <p>
          The dark bar on the left is always there. It holds Overview, Cases, Law table and Help (and, for an administrator, Users, Case members and Audit
          log); the button at its foot folds it down to icons. The bar across the top shows where you are, a box to jump straight to a case, and your
          name: click your name to change your password or sign out.
        </p>
        <h3>In the side bar</h3>
        <dl className="stack">
          <dt>Overview</dt>
          <dd>
            The first screen after you sign in. Counts for all the cases you may open, what is waiting for a person (issues, boundaries and spans to
            confirm, probable matches), the files waiting for review, the latest jobs and cases, and whether the language model is switched on.
          </dd>
          <dt>Processing</dt>
          <dd>
            Watching the progress. Every file being read is listed with the stage it is in, an exact count such as “212 of 446 pages (47.5%)”, the
            percentage of the whole job, how long the stage has taken and an estimate of the time left. The number beside “Processing” in the side bar
            is how many jobs are running or waiting. “Worker active 4 s ago” is the last sign of life; if a job gives none for over two minutes the
            screen says in red that it looks stopped. The screen refreshes by itself every few seconds, so you can leave it open or come back later;
            a large scan keeps going when you close the page.
          </dd>
          <dt>Cases</dt>
          <dd>
            Every case you may open, as a table: FIR number, police station, court, files, pages, reports, open issues, last activity. Type in the box to
            search, click a heading to sort, use “Show” to filter, “Columns” to choose what is shown. Click a row to open the case.
          </dd>
          <dt>Law table</dt>
          <dd>Old sections and the corresponding sections of the new codes. Each is marked [verify] until a lawyer has checked it against the bare Act.</dd>
          <dt>Administration (administrators only)</dt>
          <dd>Users and their roles; who may open which case; and the audit log of every sign-in and every change.</dd>
        </dl>
        <h3>Inside a case</h3>
        <p>An open case shows its label, FIR number, police station and court at the top, and a row of tabs. The tabs follow the order of the work.</p>
        <dl className="stack">
          <dt>Overview</dt>
          <dd>
            The case at a glance, in four parts: Files (click a file for its details, fingerprint, coverage, index and actions), Reports and boundaries,
            Checks (every check must show zero before the work is complete), and Jobs.
          </dd>
          <dt>Upload</dt>
          <dd>Two buttons. “Upload charge sheet” for the bundle. “Upload additional documents handed over by the police (M33)” for papers the police gave later; it needs the report and the date received.</dd>
          <dt>Pages</dt>
          <dd>The page image with both readings side by side. “File page” is the page’s position in the PDF and is what every reference uses. “Printed” is the number on the paper.</dd>
          <dt>Spans</dt>
          <dd>Each stretch of pages and its code, as a table. Confirm, correct, reject, or add your own. One page can hold two spans (top and bottom).</dd>
          <dt>Status board</dt>
          <dd>A grid: the 34 required pieces (M01 to M32 with M29A and M29B, and M33, the police handover) down the side, the reports across the top. Click a cell to see its pages and set its status.</dd>
          <dt>Issues</dt>
          <dd>
            Everything the system could not settle by itself, serious ones first. “As a table” lists them; click one to see the page and settle it. “Page
            by page” shows them grouped under each page image.
          </dd>
          <dt>Parts</dt>
          <dd>
            The extracted details, one table per part of the charge sheet (accused, witnesses, sections and so on). Every row shows its source page, the
            exact words it was read from, who or what read it, and who confirmed it.
          </dd>
          <dt>Seizure list</dt>
          <dd>Three tables: the seized items as written, the seizure memos, and what the police supplied.</dd>
          <dt>Tally</dt>
          <dd>
            The supply register: for each seized item what was written, whether it was supplied, where it was found, original or xerox, and what is still
            missing. Click an item for the full comparison. Export the “not supplied” list as Word or PDF.
          </dd>
          <dt>Conflicts</dt>
          <dd>The same cheque or other number on two or more seized articles. Nothing is merged; you record what it is.</dd>
          <dt>Search</dt>
          <dd>Find words or meaning across the case. Every result shows its file and page and why it was returned.</dd>
        </dl>
        <h3>Reading a table</h3>
        <dl className="stack">
          <dt>Source page</dt>
          <dd>A link such as “file p. 12”. It opens that page in the page viewer, so you can check the row against the paper.</dd>
          <dt>Read by</dt>
          <dd>
            <Badge tone="neutral">Rule</Badge> an exact rule wrote the row. <Badge tone="ai">Language model</Badge> the language model suggested it. A name means a
            person entered it.
          </dd>
          <dt>Confirmed by</dt>
          <dd>
            A name with a tick means that person confirmed the row. <Badge tone="pending">not confirmed</Badge> means nobody has yet.
          </dd>
          <dt>A dash (—)</dt>
          <dd>The paper does not state that value, or it was not read. Nothing is filled in for it.</dd>
        </dl>
      </Section>

      <Section title="Words used" id="words">
        <dl className="stack">
          <dt>Book</dt>
          <dd>One uploaded PDF.</dd>
          <dt>Report</dt>
          <dd>One charge sheet (original, supplementary or further). One book may hold several; one report may spread over several books.</dd>
          <dt>Segment code</dt>
          <dd>The kind of paper: M01 to M32 are the pieces of a charge sheet; X01 to X06 are other papers; M33 is the police handover of additional documents. The kind of a seized or supplied thing (cheque, letter, CD and so on) is shown as a plain word.</dd>
          <dt>Span</dt>
          <dd>“These pages of this book are this kind of paper, for this report.”</dd>
          <dt>Status</dt>
          <dd>The decision about one piece for one report: is it there, partly there, missing, not needed, and so on.</dd>
          <dt>X99</dt>
          <dd>“Not yet labelled.” A work queue, never a final answer. It must be empty before a book is finished.</dd>
          <dt>Accepted automatically / needs a person / confirmed</dt>
          <dd>
            Every label is made by a rule or by the language model and then checked by the system. <strong>Accepted automatically</strong> = no check
            found anything against it; it counts without anyone confirming it. <strong>Needs a person</strong> = a check found a conflict or a
            mismatch (two readings name different parts, two labels on one page, the text has none of the words such a paper carries); the reason is
            shown, and you confirm or correct the label. <strong>Confirmed</strong> = a named person agreed. You can correct any label at any time. A
            label that passes the checks can still be wrong: the checks only catch what two readings disagree about.
          </dd>
          <dt>File page / printed page</dt>
          <dd>File page = position in the PDF (1 is the first page). Printed page = the number printed on the paper. They often differ; references always use the file page.</dd>
          <dt>Original / xerox / unknown</dt>
          <dd>Read only from the paper’s own wording (“original”, “xerox”, “attested copy”). If the paper does not say, it is “unknown”; the system never guesses “original”.</dd>
        </dl>
      </Section>

      <Section title="The nine statuses" id="statuses">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Status</th>
                <th scope="col">Meaning</th>
                <th scope="col">Rule</th>
              </tr>
            </thead>
            <tbody>
              {[
                ["PRESENT", "ok", "Found in full.", "Needs at least one span."],
                ["PARTIAL", "warn", "Only part of it was found.", "Needs a span."],
                ["ERROR", "bad", "It is there but contains a factual mistake to resolve.", "Needs a span; an issue is raised."],
                ["LATE", "warn", "It is there but dated after the charge sheet was filed.", "Needs a span."],
                ["MISSING", "bad", "It should be there and is not, in any book.", "Must have no span of that code."],
                ["NA", "neutral", "Not required for this report (for example no search was held).", "Must have no span of that code."],
                ["MISFILED", "violet", "It is there but bound in another report’s book.", "You must name the other report."],
                ["NOT_REPEATED", "info", "Filed once with an earlier report, which this report relies on. Nothing is missing.", "You must name the other report."],
                ["COPY_ONLY", "info", "Only a copy of another report’s paper is here.", "You must name the other report."],
              ].map(([s, tone, meaning, rule]) => (
                <tr key={s}>
                  <th scope="row">
                    <Badge tone={tone as "ok" | "warn" | "bad" | "info" | "neutral" | "violet"}>{s}</Badge>
                  </th>
                  <td>{meaning}</td>
                  <td>{rule}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted">
          MISSING and NA are different: MISSING means the paper should exist and does not; NA means it was never required. If the system refuses a
          status, it shows the rule that refused it.
        </p>
      </Section>

      <Section title="The tally: written against supplied" id="tally">
        <p>For each seized item the system looks in two places: the charge sheet bundle first, then every supplementary upload, oldest first.</p>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">You see</th>
                <th scope="col">It means</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">SUPPLIED</th>
                <td>The item was found. The references show where, with the page and whether it is an original or a xerox.</td>
              </tr>
              <tr>
                <th scope="row">PARTLY SUPPLIED</th>
                <td>Only part was found; “missing” says what is not there.</td>
              </tr>
              <tr>
                <th scope="row">PROBABLE</th>
                <td>A likely match that a person must confirm or reject. The score and both texts are shown so you can judge.</td>
              </tr>
              <tr>
                <th scope="row">NOT SUPPLIED / NOT FOUND YET</th>
                <td>Written in the seizure list, found in neither place so far. The police may still supply it; upload it when they do.</td>
              </tr>
              <tr>
                <th scope="row">IN BOTH PLACES</th>
                <td>Found in the bundle and again in a later upload. This is not an error. Both are shown and the item is counted once.</td>
              </tr>
              <tr>
                <th scope="row">Supplied but not listed</th>
                <td>A paper the police gave that no seizure list mentions.</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          <strong>How a match is made:</strong> an article is matched only with the document itself. (1) The paper is of the article’s kind and
          bears the article’s number as its own: a cheque number on the cheque, a contract number on the contract note. The reason shown beside the
          match says what agreed (number, date, amount) and, for a contract note, the values written on it (face value, principal amount, accrued
          interest, settlement amount). If the number is right but the date or the amount differs, it is only “likely” and says what differs. (2)
          Same kind, date and amount. (3) For objects, the same serial number or label. (4) Similar wording, which is only ever “likely”, and only
          when a language model is in use. A CD, pen drive or floppy is treated as an object: its contents are never opened; only what is written on
          it is compared.
        </p>
        <p>
          <strong>What is not a match:</strong> a place where the number is only written. A bank’s letter that quotes a cheque, a statement or a
          fund-flow chart that lists it, is not the cheque: it is neither counted nor shown.
        </p>
        <p>
          <strong>Conflicts:</strong> the same number on two seized articles. LOW = one original and its xerox. HIGH = two originals, or two copies with no
          original. REVIEW = the paper does not say which is which. You record one of four decisions; nothing is merged or deleted.
        </p>
      </Section>

      <Section title="What the machine does, and what it may not do" id="machine">
        <ul className="stack">
          <li>Exact rules decide; the language model (Claude) only suggests; a person confirms.</li>
          <li>
            The language model reads hard pages, proposes a code for unlabelled pages, and proposes the details and seizure items. Each thing it proposes
            must quote the exact words on the page, or it is thrown away. Its rows are marked “Language model” until you confirm them.
          </li>
          <li>When it is switched on, page text (and the image of a hard page) is sent to the Claude service to be read. Your office chose this.</li>
          <li>No machine can confirm a span, set a final status, or mark an item supplied on a guess. The database itself refuses it.</li>
          <li>Every confirmation, correction and decision is recorded with your name and the time, and the record cannot be edited.</li>
          <li>This system does not give legal advice and cites no judgment. Section numbers are working references until verified.</li>
        </ul>
      </Section>

      <Section title="All the codes" id="codes">
        <QueryView query={codes} what="the codes">
          {(d) => (
            <DataTable<SegmentCode>
              rows={d.codes}
              rowKey={(c) => c.code}
              caption="All segment codes"
              noun="codes"
              pageSize={0}
              columns={[
                { id: "code", header: "Code", value: (c) => c.code, kind: "mono", rowHeader: true },
                { id: "name", header: "What it is", value: (c) => c.name },
                { id: "group", header: "Group", value: codeGroup },
              ]}
            />
          )}
        </QueryView>
      </Section>

      <Section title="When something looks wrong" id="trouble">
        <dl className="stack">
          <dt>The upload was refused</dt>
          <dd>The message says why: not a PDF, password-protected, damaged, too large, or the same file already uploaded for this case.</dd>
          <dt>You cannot tell whether a large file is still being read</dt>
          <dd>
            Open Processing in the side bar. A running job shows its stage, its count and its percentage, and they move. A job that has stopped is
            marked in red. While a file is being read, “Continue processing” and “Mark finished” are hidden for that file and its progress is shown
            in their place.
          </dd>
          <dt>A job says “waiting for review”</dt>
          <dd>That is normal after the first reading: the system is waiting for you to confirm reports and spans, then press “Continue processing”.</dd>
          <dt>A job says a stage “did not start”</dt>
          <dd>It tells you what is needed first, for example “2 of 3 report boundaries are not confirmed by a person”.</dd>
          <dt>A job failed</dt>
          <dd>Open the job (case Overview → Jobs): the last line names the stage and the reason. Tell your administrator; the job is retried up to three times.</dd>
          <dt>“Mark finished” is refused</dt>
          <dd>The message lists what is left: unlabelled pages, unconfirmed spans, undecided statuses, or open serious issues.</dd>
          <dt>A value is wrong</dt>
          <dd>Correct it on Parts. The wrong value is kept in the record as superseded; it is not erased.</dd>
          <dt>You uploaded the wrong file, or want to remove a case</dt>
          <dd>
            An administrator can delete a file (“Delete this file”, case Overview → Files) or a whole case (“Delete case”, top of the case Overview). The button stays off until you have typed the exact name.
            Everything read from the file goes with it — pages, spans, details, seized and supplied items, tally lines — so nothing is left to
            conflict, and the rest of the case is tallied again. Delete a supplementary upload before the charge sheet it was filed for. It cannot be
            undone; the audit record keeps a note of what was deleted.
          </dd>
          <dt>You cannot change something</dt>
          <dd>Readers can only read. Reviewers upload and decide. Administrators manage users, case members and the audit record. A finished book must be reopened by an administrator before it is changed.</dd>
        </dl>
      </Section>
    </div>
  );
}

function codeGroup(c: SegmentCode): string {
  if (c.side === "supplied") return "seized / supplied thing";
  if (c.family === "X") return "other paper";
  if (c.in_form_column) return "charge sheet (a column of the form: status only)";
  return c.is_required ? "charge sheet (required)" : "charge sheet (group name)";
}
