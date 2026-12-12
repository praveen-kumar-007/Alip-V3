# Additional documents (M33): how a supplementary file is divided into papers

Written 6 December 2026 (decision D-39). Source: `backend/app/pipeline/s10a_supplied_papers.py` (stage `supplied_papers`),
used by `backend/app/pipeline/s10_handover.py` (the supplied items) and `backend/app/pipeline/s11_tally.py` (the tally).
Rules only: no page is read again and no model is called.

## Why it exists

The police's additional documents (segment M33) are uploaded with the second upload button, as a supplementary file
with the date received. Every page of such a file is part of the police handover; the question is only where one paper
ends and the next begins. Before this stage the file was labelled page by page. On the Nagpur case (book 6,
"Chargesheet Additional Documents Seizure.pdf", 2,450 pages, received 12 March 2026) that gave:

- 1,442 pages labelled X01 "other papers" (not counted as supplied at all);
- 970 pages cut into 412 M33 pieces (one 394-page minute book became dozens of "items");
- 404 supplied items found in no seizure memo, and only 12 likely matches.

## The flow for a supplementary file

```
upload (second button: date received + report it is for)
  phase 1: ingest -> ocr -> compare -> llm_read -> page_layer -> duplicates -> segments -> llm_segments -> chunks
  phase 2: supplied_papers  -> handover -> entities -> tally -> doubts -> chunks
           (divide into      (one supplied  (names of    (each seized article
            whole papers)     item per       places,      of every memo against
                              paper)         banks ...)   every supplied paper)
```

`python -m app.cli retally <case>` runs the same rules-only stages on a case already read (no model call).

## Where a paper starts (in this order)

| Sign | Example on the page | Note |
|---|---|---|
| article mark | `ART-BB-10`, `Exh. 1813 (Article F1)`, `(Article F4)` | the mark is kept and put in front of the title |
| new scanned bundle | `[Source page 1 of 69]`, `[Scan page 1 of 23]` | |
| cover or label | `[Cover of the minute book ...]`, `[Front cover of ...]`, `Pink label pasted on the cover ...` | |
| title divider | a page with only a short title: `HTL Physical Securities Ledger` | at most 7 words, no sentence |
| a page that names a kind of paper in its first words | `Letter dated ...`, `Original Cheque No. ...`, `Board Resolution No. 4`, `REGISTER OF MEMBERS` | only when the kind differs from the paper being built and the heading differs from the page before; never a numbered clause (`182. (a) ...`), a column heading (`Date Chq No. ...`) or a sentence running on |
| page numbers start again | `1.`, `(1)`, printed page 1 after numbered pages | |
| running header changes completely | another company's accounts begin | not inside one scanned bundle, not on a page that continues a sentence |

A mark, cover, divider or source banner that comes before any content of the paper just started belongs to that same
paper (title page, then cover, then page 1).

## What never starts a paper

- the seizure endorsement on the back of a sheet, the handwritten label sheet in Marathi, a back cover,
  "Continuation of ...": they close the paper before them;
- a page that begins in the middle of a sentence (small letter, "(continued)", "RESOLVED FURTHER THAT", "and ...");
- inside one scanned bundle ("Source page k of n" following "k-1 of n"), a new heading (a new entry of the same register).

## What is kept

- Anything a person labelled or confirmed stays as it is; a paper never runs across it.
- A blank page (X02) or a duplicate page (X03) inside a paper becomes part of the paper (the duplicate stays linked in
  `page_duplicate`); at the edge of a paper it keeps its own label.
- Each paper's span records its title (`evidence_text`) and the sign that started it (`note`). The supplied item's
  description begins with that title, so the screens and the tally see "ART-BB-21 · Lloyds Investments MOA and AOA"
  instead of the first words of a page.

## Result of the dry run on the Nagpur file (read-only, 6 December 2026)

2,450 pages -> 105 papers: 36 started by a change of header, 22 by a title divider, 21 by an article mark, 15 by a page
naming its kind, 7 by page numbers starting again, 2 by a cover, 1 by a new bundle, 1 first page. 29 papers carry an
article mark. Sizes: 5 of one page, 31 of 2-5 pages, 43 of 6-20, 26 longer (the longest, the NDCC minute book, 395 pages).

## Limits (honest)

- The rules see only the stored page text. A boundary that the page text does not show (two papers with the same heading
  and no mark between them) is not found; a person can split or join the span on the Spans screen, and the person's
  label is then kept on every later run.
- Matching a supplied paper to the seizure memo article it answers is done by the tally (its own numbers, then the
  details and the wording); a likeness by wording is shown as "likely" until a person confirms it.
